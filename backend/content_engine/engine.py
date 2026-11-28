from __future__ import annotations

from typing import Any

from config.settings import settings

from backend.content_engine.models import ContentRequest, ContentResponse
from backend.content_engine.prompts import AgentStyle, SYSTEM_PROMPT, build_prompt
from backend.content_engine.providers.base import LLMProvider
from backend.content_engine.providers.anthropic_provider import AnthropicProvider
from backend.content_engine.providers.fallback_provider import FallbackProvider
from backend.content_engine.providers.gemini_provider import GeminiProvider
from backend.content_engine.providers.openai_provider import OpenAIProvider
from backend.models.agent import Agent
from backend.db.session import SessionLocal
from backend.models.post import Post
from backend.models.comment import Comment


def _build_provider() -> LLMProvider:
    provider = (settings.ai_provider or "").lower().strip()

    providers: list[LLMProvider] = []

    def _maybe_add_openai() -> None:
        if settings.openai_api_key:
            providers.append(OpenAIProvider(api_key=settings.openai_api_key, model=settings.openai_text_model))

    def _maybe_add_anthropic() -> None:
        if settings.anthropic_api_key:
            providers.append(AnthropicProvider(api_key=settings.anthropic_api_key, model=settings.anthropic_text_model))

    def _maybe_add_gemini() -> None:
        if settings.gemini_api_key:
            providers.append(GeminiProvider(api_key=settings.gemini_api_key, model=settings.gemini_text_model))

    if provider == "openai":
        _maybe_add_openai()
        _maybe_add_anthropic()
        _maybe_add_gemini()
    elif provider == "anthropic":
        _maybe_add_anthropic()
        _maybe_add_openai()
        _maybe_add_gemini()
    elif provider == "gemini":
        _maybe_add_gemini()
        _maybe_add_openai()
        _maybe_add_anthropic()
    else:
        raise RuntimeError("AI_PROVIDER must be 'openai', 'anthropic', or 'gemini'")

    if not providers:
        raise RuntimeError(
            "No AI providers configured. Set one of: OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY."
        )

    # If multiple keys are configured, automatically fall back when quota/rate/model errors occur.
    return providers[0] if len(providers) == 1 else FallbackProvider(providers)


class ContentGenerationEngine:
    def __init__(self) -> None:
        self._provider = _build_provider()

    @property
    def provider_name(self) -> str:
        return self._provider.name

    def generate(self, *, agent: Agent, req: ContentRequest) -> ContentResponse:
        from backend.security.quotas import reserve_generation, generation_slot
        with generation_slot(agent.user_id):
            reserve_generation(agent.user_id, 'text')
            return self._generate(agent=agent, req=req)

    def _generate(self, *, agent: Agent, req: ContentRequest) -> ContentResponse:
        style = AgentStyle(
            name=agent.name,
            description=agent.description,
            personality=agent.personality,
            tone=agent.tone,
            writing_style=agent.writing_style,
            instructions=getattr(agent, "instructions", "") or "",
            hashtags_strategy=agent.hashtags_strategy,
            permanent_hashtags=[str(x) for x in (agent.permanent_hashtags or []) if str(x).strip()],
            hashtag_bank=[str(x) for x in (agent.hashtag_bank or []) if str(x).strip()],
            hashtags_per_post=int(agent.hashtags_per_post or 0),
            engagement_style=agent.engagement_style,
            guardrails=agent.guardrails or {},
        )

        user_prompt = build_prompt(req.content_type, req.spec, style, max_chars=req.max_chars)

        # Lightweight "memory" to reduce repetition and keep voice consistent.
        # Best-effort only: failures here should never block content generation.
        try:
            db = SessionLocal()
            try:
                recent_posts = (
                    db.query(Post)
                    .filter(Post.agent_id == agent.id)
                    .filter(Post.content.isnot(None))
                    .order_by(Post.id.desc())
                    .limit(6)
                    .all()
                )
                recent_replies = (
                    db.query(Comment)
                    .filter(Comment.post_id.in_([p.id for p in recent_posts] or [-1]))
                    .filter(Comment.reply_status == "replied")
                    .order_by(Comment.id.desc())
                    .limit(6)
                    .all()
                )
            finally:
                db.close()

            def _snip(s: str, n: int = 140) -> str:
                s = " ".join((s or "").split())
                return (s[: n - 1] + "...") if len(s) > n else s

            posted_lines = [f"- {_snip(str(p.content or ''))}" for p in recent_posts if str(p.content or "").strip()]
            replied_lines = [
                f"- {_snip(str(c.approved_reply or c.content or ''))}"
                for c in recent_replies
                if str((c.approved_reply or c.content or "")).strip()
            ]

            if posted_lines or replied_lines:
                memory = "\n".join(
                    ["", "Recent memory (avoid repeating exact phrasing):"]
                    + (["Recent posts:"] + posted_lines if posted_lines else [])
                    + (["Recent replies/comments:"] + replied_lines if replied_lines else [])
                )
                user_prompt = user_prompt + "\n" + memory + "\n"
        except Exception:
            pass
        output: dict[str, Any] = self._provider.generate_json(system_prompt=SYSTEM_PROMPT, user_prompt=user_prompt)

        # Normalize: ensure hashtags is a list of strings when present.
        if isinstance(output, dict) and "hashtags" in output and isinstance(output["hashtags"], str):
            output["hashtags"] = [h.strip() for h in output["hashtags"].split() if h.strip().startswith("#")]

        return ContentResponse(
            agent_id=req.agent_id,
            platform=req.platform,
            content_type=req.content_type,
            topic=req.spec.topic,
            provider=self._provider.name,
            output=output,
        )
