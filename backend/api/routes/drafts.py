from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.draft import DraftApproveRequest, DraftGenerateRequest, DraftResponse, DraftVariantResponse
from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.models import ContentRequest, ViralPostSpec
from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.draft import Draft
from backend.models.draft_variant import DraftVariant
from backend.models.page import Page
from backend.models.post import Post
from backend.security.guardrails import validate_post
from backend.publishing import dispatch_post

router = APIRouter()


def _compose_text(*, content_type: str, out: dict) -> str:
    if content_type in ["meme_post", "quote_image", "carousel_post", "image_post", "caption"]:
        caption = str(out.get("caption") or out.get("caption_text") or "").strip()
        hashtags = out.get("hashtags") or []
        tags = " ".join([str(h).strip() for h in hashtags if str(h).strip()]) if isinstance(hashtags, list) else str(hashtags).strip()
        return (caption + (("\n\n" + tags) if tags else "")).strip()

    if content_type == "hashtags":
        hashtags = out.get("hashtags") or []
        return " ".join([str(h).strip() for h in hashtags if str(h).strip()]) if isinstance(hashtags, list) else str(hashtags).strip()

    hook = str(out.get("hook") or "").strip()
    insight = str(out.get("insight") or "").strip()
    body = str(out.get("body") or "").strip()
    cta = str(out.get("call_to_action") or "").strip()
    hashtags = out.get("hashtags") or []
    tags = " ".join([str(h).strip() for h in hashtags if str(h).strip()]) if isinstance(hashtags, list) else str(hashtags).strip()
    try:
        from backend.content_engine.postprocess import collapse_redundant_segments, dedupe_repeated_text

        hook, insight, body, cta = collapse_redundant_segments(hook=hook, insight=insight, body=body, cta=cta)
    except Exception:
        pass

    core = "\n\n".join([x for x in [hook, insight, body, cta] if x])
    combined = (core + (("\n\n" + tags) if tags else "")).strip()
    try:
        from backend.content_engine.postprocess import dedupe_repeated_text

        combined = dedupe_repeated_text(combined)
    except Exception:
        pass
    return combined


@router.post("/generate", response_model=DraftResponse)
def generate_draft(payload: DraftGenerateRequest, db: Session = Depends(get_db)) -> DraftResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    page = db.get(Page, agent.page_id)
    if not page:
        raise HTTPException(status_code=400, detail="Agent page not found")

    engine = ContentGenerationEngine()
    prepared: list[str] = []
    issues_agg: list[str] = []
    for i in range(int(payload.variants or 1)):
        req = ContentRequest(
            agent_id=agent.id,
            platform="facebook",
            content_type=payload.content_type,  # type: ignore[arg-type]
            spec=ViralPostSpec(topic=payload.topic, tone=[x for x in [agent.tone or "engaging", agent.writing_style or "", "short"] if x], include_question=True),
            max_chars=payload.max_chars,
        )
        res = engine.generate(agent=agent, req=req)
        out = res.output or {}
        text = _compose_text(content_type=payload.content_type, out=out)
        issues = validate_post(text=text, guardrails=agent.guardrails or {})
        if issues:
            issues_agg.extend(issues)

        prepared.append(text)

    # Save the draft and all variants together after generation succeeds.
    draft = Draft(agent_id=agent.id, page_id=page.id, topic=payload.topic, content_type=payload.content_type,
                  status="pending", guardrails_report={"issues": sorted(set(issues_agg))})
    db.add(draft)
    db.flush()
    variants = [DraftVariant(draft_id=draft.id, variant_index=index, content=text) for index, text in enumerate(prepared)]
    db.add_all(variants)
    db.commit()
    for v in variants:
        db.refresh(v)

    return DraftResponse(
        id=draft.id,
        agent_id=draft.agent_id,
        page_id=draft.page_id,
        topic=draft.topic,
        content_type=draft.content_type,
        status=draft.status,
        guardrails_report=draft.guardrails_report or {},
        created_at=draft.created_at,
        variants=[
            DraftVariantResponse(
                id=v.id,
                variant_index=v.variant_index,
                content=v.content,
                media_url=v.media_url,
                media_kind=v.media_kind,
                created_at=v.created_at,
            )
            for v in variants
        ],
    )


@router.get("", response_model=list[DraftResponse])
def list_drafts(agent_id: int | None = None, status: str | None = None, limit: int = 50, offset: int = 0, db: Session = Depends(get_db)) -> list[DraftResponse]:
    if not 1 <= limit <= 200 or not 0 <= offset <= 100000:
        raise HTTPException(422, 'Invalid pagination')
    q = db.query(Draft)
    if agent_id is not None:
        q = q.filter(Draft.agent_id == agent_id)
    if status is not None:
        q = q.filter(Draft.status == status)
    drafts = q.order_by(Draft.id.desc()).offset(offset).limit(limit).all()
    variants: dict[int, list[DraftVariant]] = {}
    if drafts:
        rows = db.query(DraftVariant).filter(DraftVariant.draft_id.in_([draft.id for draft in drafts])).order_by(DraftVariant.variant_index.asc()).all()
        for row in rows:
            variants.setdefault(row.draft_id, []).append(row)

    out: list[DraftResponse] = []
    for d in drafts:
        vars_ = variants.get(d.id, [])
        out.append(
            DraftResponse(
                id=d.id,
                agent_id=d.agent_id,
                page_id=d.page_id,
                topic=d.topic,
                content_type=d.content_type,
                status=d.status,
                guardrails_report=d.guardrails_report or {},
                created_at=d.created_at,
                variants=[
                    DraftVariantResponse(
                        id=v.id,
                        variant_index=v.variant_index,
                        content=v.content,
                        media_url=v.media_url,
                        media_kind=v.media_kind,
                        created_at=v.created_at,
                    )
                    for v in vars_
                ],
            )
        )
    return out


@router.post("/{draft_id}/approve")
def approve_draft(draft_id: int, payload: DraftApproveRequest, db: Session = Depends(get_db)) -> dict:
    d = db.query(Draft).filter(Draft.id == draft_id).with_for_update().first()
    if not d:
        raise HTTPException(status_code=404, detail="Draft not found")
    if d.status == "approved":
        return {"ok": True, "skipped": True, "reason": "already approved"}

    v = db.get(DraftVariant, payload.variant_id)
    if not v or v.draft_id != d.id:
        raise HTTPException(status_code=400, detail="Invalid variant_id for draft")

    # Guardrails re-check at approval time
    agent = db.get(Agent, d.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Agent not found")
    issues = validate_post(text=v.content, guardrails=agent.guardrails or {})
    if issues:
        raise HTTPException(status_code=400, detail={"guardrails_blocked": issues})

    # Claim in the same transaction as creating the post. The conditional update
    # also prevents duplicate approvals on SQLite, where FOR UPDATE is ignored.
    claimed = db.query(Draft).filter(Draft.id == draft_id, Draft.status == "pending").update(
        {Draft.status: "approved"}, synchronize_session=False
    )
    if not claimed:
        db.rollback()
        return {"ok": True, "skipped": True, "reason": "draft is no longer pending"}

    post = Post(
        agent_id=d.agent_id,
        page_id=d.page_id,
        content=v.content,
        media_url=v.media_url,
        content_type=d.content_type,
        scheduled_time=payload.scheduled_time,
        post_status="queued" if payload.publish_now else ("scheduled" if payload.scheduled_time else "draft"),
        approved=True,
        approved_at=datetime.now(timezone.utc),
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    if payload.publish_now:
        dispatch_post(post.id)

    return {"ok": True, "post_id": post.id}
