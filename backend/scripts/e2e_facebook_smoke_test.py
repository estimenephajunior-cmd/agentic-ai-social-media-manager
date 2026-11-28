from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Allow running as a standalone script (adds repo root so `import backend...` works).
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.models import ContentRequest, ViralPostSpec
from backend.content_engine.postprocess import collapse_redundant_segments, dedupe_repeated_text
from backend.db.session import SessionLocal
from backend.media_engine.engine import MediaGenerationEngine
from backend.media_engine.models import MediaGenerateRequest
from backend.models.agent import Agent
from backend.models.page import Page
from backend.models.post import Post
from backend.workers import tasks


def _assemble_text_post(out: dict[str, Any]) -> str:
    hook = str(out.get("hook") or "").strip()
    insight = str(out.get("insight") or "").strip()
    body = str(out.get("body") or "").strip()
    cta = str(out.get("call_to_action") or "").strip()
    hook, insight, body, cta = collapse_redundant_segments(hook=hook, insight=insight, body=body, cta=cta)
    txt = "\n\n".join([x for x in [hook, insight, body, cta] if x]).strip()
    return dedupe_repeated_text(txt)


def main() -> int:
    ap = argparse.ArgumentParser(description="End-to-end smoke test: generate + publish FB text/image/story/schedule.")
    ap.add_argument("--agent-id", type=int, default=1)
    ap.add_argument("--page-id", type=int, default=None)
    ap.add_argument("--quote-template", type=str, default="quote_8_black_center")
    ap.add_argument("--llm-calls", type=int, default=1, help="How many LLM generations to attempt (default 1).")
    ap.add_argument("--yes", action="store_true", help="Actually publish to Facebook (external side effects).")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        agent = db.get(Agent, int(args.agent_id))
        if not agent:
            raise SystemExit(f"Agent not found: {args.agent_id}")

        page_id = int(args.page_id) if args.page_id is not None else int(agent.page_id)
        page = db.get(Page, page_id)
        if not page:
            raise SystemExit(f"Page not found: {page_id}")
        if page.platform != "facebook":
            raise SystemExit(f"Page is not facebook: {page.platform}")

        print(f"Using agent={agent.id} {agent.name!r} status={agent.status} page={page.id} {page.page_name!r}")
        print(f"Publish enabled: {bool(args.yes)}")

        ce = ContentGenerationEngine()
        me = MediaGenerationEngine()

        now = datetime.now(timezone.utc)
        topic_prefix = f"E2E TEST {now.strftime('%Y-%m-%d %H:%M:%S')} UTC"

        def _safe_generate_text_post(prompt_topic: str) -> str:
            req = ContentRequest(
                agent_id=agent.id,
                platform="facebook",
                content_type="text_post",
                spec=ViralPostSpec(topic=prompt_topic),
                max_chars=600,
            )
            try:
                res = ce.generate(agent=agent, req=req)
                out = res.output or {}
                return _assemble_text_post(out)
            except Exception as e:
                # Keep the test going even if the LLM is rate-limited.
                return (
                    f"{topic_prefix}: (LLM unavailable) This is a test post to verify publishing works.\n\n"
                    f"Error: {type(e).__name__}"
                ).strip()

        # 1) Text post (immediate) - only LLM call required for the whole run.
        text_content = _safe_generate_text_post(
            f"{topic_prefix}: Write ONE short post about discipline. Do not repeat yourself."
        )

        # 2) Image post (quote image) - use fixed content to avoid extra LLM quota usage.
        quote_text = "Patience is quiet power."
        quote_attr = "E2E Test"
        quote_caption = f"{topic_prefix}: Image post smoke test."

        asset = me.generate(
            MediaGenerateRequest(
                agent_id=agent.id,
                kind="quote_image",
                text=quote_text,
                attribution=quote_attr,
                template=str(args.quote_template),
                provider="render",
                size="1024x1024",
                return_b64=False,
            )
        )

        # 3) Story (photo story) using a rendered vertical twitter-style snapshot (fixed text).
        story_text = "Keep it calm. Keep it moving."
        # Ensure story text is short and not hashtag spammy.
        story_text = story_text.split("\n\n#")[0].strip()
        story_text = " ".join(story_text.split())
        if len(story_text) > 220:
            story_text = story_text[:220].rstrip() + "..."

        raw = (agent.name or "agent").strip().lower()
        handle = "".join([c for c in raw if c.isalnum() or c == "_"])[:15] or "agent"
        story_template = str(getattr(agent, "story_template", "twitter_dark") or "twitter_dark")
        story_asset = None
        for attempt in range(3):
            try_text = story_text
            if attempt == 1 and len(try_text) > 140:
                try_text = try_text[:140].rstrip() + "..."
            if attempt == 2 and len(try_text) > 96:
                try_text = try_text[:96].rstrip() + "..."
            try:
                story_asset = me.generate(
                    MediaGenerateRequest(
                        agent_id=agent.id,
                        kind="twitter_style",
                        text=try_text,
                        template=story_template,
                        display_name=agent.name,
                        handle=f"@{handle}",
                        verified=True,
                        provider="render",
                        size="1080x1920",
                        return_b64=False,
                    )
                )
                story_text = try_text
                break
            except RuntimeError as e:
                if "text_too_long_for_twitter_template" not in str(e):
                    raise
                continue
        if story_asset is None:
            raise RuntimeError("Failed to render story snapshot after retries (text too long).")

        # 4) Scheduled text post (internal scheduler) - reuse the generated text (keeps the test faithful).
        sched_content = (text_content + "\n\n(Scheduled test)").strip()
        sched_time = now + timedelta(minutes=7)

        print("\n=== DRY RUN CONTENT ===")
        print("\n[TEXT POST]\n" + text_content)
        print("\n[IMAGE POST CAPTION]\n" + quote_caption)
        print("\n[IMAGE ASSET URL]\n" + str(asset.url))
        print("\n[STORY TEXT]\n" + story_text)
        print("\n[STORY ASSET URL]\n" + str(story_asset.url))
        print("\n[SCHEDULED TEXT POST @]\n" + sched_time.isoformat())
        print("\n[SCHEDULED TEXT POST CONTENT]\n" + sched_content)

        if not args.yes:
            print("\nPublish disabled. Re-run with --yes to actually publish to Facebook.")
            return 0

        # Create Post records and publish via the same worker task used in production.
        created: list[Post] = []

        p1 = Post(agent_id=agent.id, page_id=page.id, content=text_content, media_url=None, content_type="text_post", post_status="queued", approved=True)
        db.add(p1)
        db.commit()
        db.refresh(p1)
        created.append(p1)

        p2 = Post(
            agent_id=agent.id,
            page_id=page.id,
            content=quote_caption or "",
            media_url=str(asset.url),
            content_type="quote_image",
            post_status="queued",
            approved=True,
        )
        db.add(p2)
        db.commit()
        db.refresh(p2)
        created.append(p2)

        p3 = Post(
            agent_id=agent.id,
            page_id=page.id,
            content=story_text,
            media_url=str(story_asset.url),
            content_type="story_image",
            post_status="queued",
            approved=True,
        )
        db.add(p3)
        db.commit()
        db.refresh(p3)
        created.append(p3)

        p4 = Post(
            agent_id=agent.id,
            page_id=page.id,
            content=sched_content,
            media_url=None,
            content_type="text_post",
            scheduled_time=sched_time,
            post_status="scheduled",
            approved=True,
            approved_at=datetime.now(timezone.utc),
        )
        db.add(p4)
        db.commit()
        db.refresh(p4)
        created.append(p4)

        print("\n=== PUBLISHING ===")
        for p in created[:3]:
            print(f"Publishing post_id={p.id} kind={p.content_type} ...")
            # call synchronously (no celery needed)
            r = tasks.publish_post(p.id)
            print(f" -> {r}")

        # Simulate "time flies": move scheduled time into the past and run the scheduler tick.
        p4.scheduled_time = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()

        # Monkeypatch delay -> direct call for this smoke test.
        old_delay = getattr(tasks.publish_post, "delay", None)
        try:
            tasks.publish_post.delay = lambda pid: tasks.publish_post(pid)  # type: ignore[method-assign]
            sched_result = tasks.publish_due_scheduled_posts()
        finally:
            if old_delay is not None:
                tasks.publish_post.delay = old_delay  # type: ignore[method-assign]

        print(f"Scheduler result: {sched_result}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
