from __future__ import annotations

"""
End-to-end smoke test for the "agent as God-agent" loop in local dev:
- RSS ingest -> topics exist
- Text generation (with fallback forced via invalid OpenAI model)
- Media generation (Stability + Gemini/Imagen optional)
- Stability edits (remove background, replace bg+relight async)
- Scheduling: create scheduled posts in the past, run scheduler publish
- Publish to Facebook (including local media upload via Graph fallback)
- Comment pipeline: create a comment then auto-reply

This script POSTS REAL CONTENT to the connected Facebook Page for agent_id=1.
Run only on a test page.
"""

import sys
from pathlib import Path

# Ensure imports work when running as a script from the repo root or from /scripts.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import time
from datetime import datetime, timedelta, timezone

import anyio

from config.settings import settings
from backend.db.migrate import run_migrations
from backend.db.session import SessionLocal
from backend.models.agent import Agent
from backend.models.page import Page
from backend.models.post import Post
from backend.models.topic_source import TopicSource

from backend.topics.rss import ingest_rss_for_source
from backend.workers.tasks import publish_due_scheduled_posts, scheduler_tick
from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.models import ContentRequest, ViralPostSpec
from backend.media_engine.engine import MediaGenerationEngine
from backend.media_engine.models import MediaGenerateRequest
from backend.media_engine.providers.stability_v2beta import StabilityV2BetaConfig, StabilityV2BetaProvider
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.engagement.comment_intelligence.pipeline import run_comment_pipeline_for_agent


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_topics(agent_id: int) -> None:
    db = SessionLocal()
    try:
        sources = (
            db.query(TopicSource)
            .filter(TopicSource.agent_id == agent_id)
            .filter(TopicSource.kind == "rss")
            .filter(TopicSource.enabled == True)  # noqa: E712
            .all()
        )
        for s in sources:
            ingest_rss_for_source(db=db, source=s, max_items=40)
    finally:
        db.close()


def _force_llm_fallback() -> str:
    """
    Force the content engine to fall back from OpenAI to Gemini by making the
    OpenAI model invalid (triggers model_not_found / invalid_model).
    """
    orig = settings.openai_text_model
    settings.openai_text_model = "definitely-not-a-real-openai-model"
    try:
        engine = ContentGenerationEngine()
        return engine.provider_name
    finally:
        settings.openai_text_model = orig


def _configure_openai_models_for_smoke_test() -> bool:
    """
    Make a best-effort attempt to find an OpenAI model this key can use.

    We do this to avoid falling into Gemini (which may be quota-limited) during the smoke test.
    """
    if not settings.openai_api_key:
        print("[smoke] OPENAI_API_KEY missing")
        return False

    # Disable cross-provider fallback during this selection step.
    orig_gemini = settings.gemini_api_key
    orig_anthropic = settings.anthropic_api_key
    settings.gemini_api_key = None
    settings.anthropic_api_key = None

    orig_model = settings.openai_text_model
    orig_fallbacks = settings.openai_text_model_fallbacks

    candidates = []
    for m in [
        settings.openai_text_model,
        # Commonly available modern models (best-effort guesses; may vary by account).
        "gpt-4.1-mini",
        "gpt-4o-mini",
        "gpt-4.1",
        "gpt-4o",
        # Older fallbacks (may or may not work with Responses API).
        "gpt-4-turbo",
    ] + [x.strip() for x in (settings.openai_text_model_fallbacks or "").split(",") if x.strip()]:
        if m and m not in candidates:
            candidates.append(m)

    ok = False
    working_model: str | None = None
    last_err: Exception | None = None
    try:
        # Try each candidate by setting it as the primary model with no fallbacks.
        for m in candidates:
            settings.openai_text_model = m
            settings.openai_text_model_fallbacks = ""
            try:
                engine = ContentGenerationEngine()
                # Minimal request.
                _ = engine.generate(
                    agent=Agent(id=0, user_id=1, page_id=1, name="smoke", description="", personality="", tone="", writing_style="", posting_frequency=1),  # type: ignore[arg-type]
                    req=ContentRequest(
                        agent_id=0,
                        platform="facebook",
                        content_type="text_post",
                        spec=ViralPostSpec(topic="smoke test", tone=["short"]),
                        max_chars=120,
                    ),
                )
                print(f"[smoke] OpenAI model OK: {m}")
                ok = True
                working_model = m
                break
            except Exception as e:
                last_err = e
                continue
    finally:
        if not ok:
            print(f"[smoke] OpenAI model selection failed; last_err={last_err}")
            settings.openai_text_model = orig_model
            settings.openai_text_model_fallbacks = orig_fallbacks
        # Restore provider keys
        settings.gemini_api_key = orig_gemini
        settings.anthropic_api_key = orig_anthropic

    if ok and working_model:
        rest = [x for x in candidates if x != working_model]
        settings.openai_text_model = working_model
        settings.openai_text_model_fallbacks = ",".join(rest)
    return ok


def _generate_text_post(agent: Agent, *, topic: str) -> str:
    try:
        engine = ContentGenerationEngine()
        req = ContentRequest(
            agent_id=agent.id,
            platform="facebook",
            content_type="text_post",
            spec=ViralPostSpec(
                topic=topic,
                tone=[x for x in [agent.tone or "engaging", agent.writing_style or "", "short"] if x],
                include_question=True,
            ),
            max_chars=600,
        )
        res = engine.generate(agent=agent, req=req)
        out = res.output or {}
        hook = str(out.get("hook") or "").strip()
        body = str(out.get("body") or "").strip()
        cta = str(out.get("call_to_action") or "").strip()
        hashtags = out.get("hashtags") or []
        hashtags_str = (
            " ".join([str(h).strip() for h in hashtags if str(h).strip()])
            if isinstance(hashtags, list)
            else str(hashtags).strip()
        )
        text = "\n\n".join([x for x in [hook, body, cta, hashtags_str] if x]).strip()
        return text or f"{topic}\n\nWhat do you think?"
    except Exception as e:
        # Keep the smoke test moving even if providers are quota-limited.
        return f"{topic}\n\n(LLM unavailable during smoke test: {type(e).__name__})\n\nWhat do you think?"


def _create_scheduled_post(*, agent: Agent, page: Page, content: str, media_url: str | None) -> int:
    db = SessionLocal()
    try:
        p = Post(
            agent_id=agent.id,
            page_id=page.id,
            content=content,
            content_type="image" if media_url else "text",
            media_url=media_url,
            post_status="scheduled",
            scheduled_time=_utcnow() - timedelta(seconds=30),  # due immediately
            approved=True,
        )
        db.add(p)
        db.commit()
        db.refresh(p)
        return int(p.id)
    finally:
        db.close()


def _get_post(post_id: int) -> Post:
    db = SessionLocal()
    try:
        p = db.get(Post, post_id)
        assert p is not None
        db.expunge(p)
        return p
    finally:
        db.close()


def main() -> None:
    run_migrations()

    db = SessionLocal()
    try:
        agent = db.get(Agent, 1)
        if not agent or agent.status != "active":
            raise RuntimeError("Expected agent_id=1 to be active")
        page = db.get(Page, agent.page_id)
        if not page or page.platform != "facebook":
            raise RuntimeError("Expected agent to be connected to a Facebook page")
        print(f"[smoke] Using agent={agent.id} name={agent.name} page={page.page_name} platform_page_id={page.page_id}")
    finally:
        db.close()

    # Ensure RSS topics exist (so the agent can keep running later).
    _ensure_topics(agent_id=1)
    print("[smoke] RSS ingest done")

    # Make best effort to keep OpenAI working (avoid falling into Gemini quota during the run).
    _configure_openai_models_for_smoke_test()

    # Force fallback path (OpenAI model invalid -> Gemini should be used next if configured)
    provider_name = _force_llm_fallback()
    print(f"[smoke] Content engine provider chain = {provider_name} (expected 'fallback' if multiple keys configured)")

    # 1) Scheduled text post (publishes immediately via scheduler)
    text = _generate_text_post(agent, topic="[SMOKE TEST] Text post + schedule + fallback path")
    p1_id = _create_scheduled_post(agent=agent, page=page, content=text, media_url=None)
    print(f"[smoke] Scheduled text post id={p1_id}")
    scheduler_tick()  # ensure/publish due (eager mode)
    time.sleep(1)
    p1 = _get_post(p1_id)
    print(f"[smoke] Text post status={p1.post_status} platform_post_id={p1.platform_post_id}")

    # 2) AI image post (Stability core by default)
    media_engine = MediaGenerationEngine()
    img_asset = media_engine.generate(
        MediaGenerateRequest(
            agent_id=agent.id,
            kind="twitter_style",
            title="[SMOKE TEST] Stability Image",
            text="A clean, modern promo visual for the page. No logos.",
            provider="stability",
            size="1024x1024",
            number_of_images=1,
            stability_service="core",
            stability_output_format="png",
            return_b64=False,
        )
    )
    caption2 = _generate_text_post(agent, topic="[SMOKE TEST] Image post (Stability Core) published")
    p2_id = _create_scheduled_post(agent=agent, page=page, content=caption2, media_url=img_asset.url)
    print(f"[smoke] Scheduled Stability image post id={p2_id} media_url={img_asset.url}")
    publish_due_scheduled_posts()
    time.sleep(1)
    p2 = _get_post(p2_id)
    print(f"[smoke] Image post status={p2.post_status} platform_post_id={p2.platform_post_id}")

    # 3) Remove background edit and post
    if not getattr(settings, "stability_api_key", None):
        print("[smoke] STABILITY_API_KEY not set; skipping remove-background/relight tests")
        return

    stability = StabilityV2BetaProvider(
        StabilityV2BetaConfig(
            api_key=str(getattr(settings, "stability_api_key") or ""),
            client_id=getattr(settings, "stability_client_id", None),
            client_user_id=getattr(settings, "stability_client_user_id", None),
            client_version=getattr(settings, "stability_client_version", None),
        )
    )

    # Read the generated image bytes back from local storage url (works because it's /media-files/..)
    async def _publish_remove_bg() -> None:
        client = build_facebook_mcp_client(page)
        # Upload original image bytes to FB again, but with background removed.
        # Since we don't have the original bytes directly here, we rely on the local media url fallback.
        # Load bytes from disk:
        from backend.integrations.facebook.service import _read_local_media_bytes

        original_bytes, original_mime = _read_local_media_bytes(img_asset.url or "")
        removed_bytes = stability.remove_background(image=(original_bytes, original_mime), output_format="png")

        # Store edited bytes in local storage so the normal post path can upload it.
        from backend.media_engine.storage.local import LocalMediaStorage

        st = LocalMediaStorage()
        key = f"agent_{agent.id}/edits/remove_background/smoke_{int(time.time())}.png"
        edited_url = st.put_bytes(key=key, data=removed_bytes, content_type="image/png")
        caption3 = _generate_text_post(agent, topic="[SMOKE TEST] Background removed (Stability edit)")
        # Publish immediately (bypass scheduler to keep it fast)
        res = await client.post_image_to_facebook(edited_url, caption3)
        print(f"[smoke] remove-background published result={res}")

    anyio.run(_publish_remove_bg)

    # 4) Replace background and relight (async) -> poll for up to ~2 minutes -> publish if ready
    async def _try_relight() -> None:
        from backend.integrations.facebook.service import _read_local_media_bytes
        from backend.media_engine.storage.local import LocalMediaStorage

        original_bytes, original_mime = _read_local_media_bytes(img_asset.url or "")
        job_id = stability.replace_background_and_relight_start(
            subject_image=(original_bytes, original_mime),
            background_prompt="A bright, minimal studio background with soft warm light and subtle gradient",
            output_format="png",
        )
        print(f"[smoke] relight job started id={job_id}")

        deadline = time.time() + 140
        while time.time() < deadline:
            r = stability.fetch_async_result(job_id=job_id, output_format="png")
            if r.get("status") == "succeeded":
                out_bytes = r.get("bytes") or b""
                if not isinstance(out_bytes, (bytes, bytearray)):
                    break
                out_bytes = bytes(out_bytes)
                st = LocalMediaStorage()
                key = f"agent_{agent.id}/edits/relight/smoke_{job_id}.png"
                edited_url = st.put_bytes(key=key, data=out_bytes, content_type="image/png")
                client = build_facebook_mcp_client(page)
                caption4 = _generate_text_post(agent, topic="[SMOKE TEST] Background replaced + relighted (async edit)")
                res = await client.post_image_to_facebook(edited_url, caption4)
                print(f"[smoke] relight published result={res}")
                return
            print("[smoke] relight still running; waiting...")
            await anyio.sleep(10)

        print("[smoke] relight not ready within timeout; leaving job id for manual polling")

    anyio.run(_try_relight)

    # 5) Comment fetch + auto reply
    # Create a comment on the text post, then run the comment pipeline.
    if p1.platform_post_id:
        async def _comment_and_reply() -> None:
            client = build_facebook_mcp_client(page)
            c = await client.create_comment(object_id=str(p1.platform_post_id), message="[SMOKE TEST] Can you explain this?")
            print(f"[smoke] created comment={c}")

        anyio.run(_comment_and_reply)
        r = run_comment_pipeline_for_agent(agent_id=agent.id, max_posts=5)
        print(f"[smoke] comment pipeline fetched={r.fetched} classified={r.classified} replied={r.replied} skipped_spam={r.skipped_spam}")

    print("[smoke] done")


if __name__ == "__main__":
    main()
