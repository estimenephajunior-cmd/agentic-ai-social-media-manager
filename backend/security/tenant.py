"""Apply ownership at the API session boundary; background worker sessions remain unscoped.

Both reads and ORM bulk updates/deletes are filtered. Flush validation prevents
cross-tenant foreign keys and forged user_id fields in new/edited objects.
"""
from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.orm import Session, with_loader_criteria

from backend.models.user import User
from backend.models.page import Page
from backend.models.agent import Agent
from backend.models.post import Post
from backend.models.comment import Comment
from backend.models.analytics import Analytics
from backend.models.page_metric import PageMetric
from backend.models.topic import Topic
from backend.models.topic_source import TopicSource
from backend.models.media_asset import MediaAsset
from backend.models.agent_action_log import AgentActionLog
from backend.models.draft import Draft
from backend.models.draft_variant import DraftVariant
from backend.models.engagement_task import EngagementTask
from backend.models.auth_session import AuthSession
from backend.models.operations import Job, ReplyAttempt, SecurityEvent, AlertAcknowledgement, GenerationUsage, GenerationLease


def _criteria(uid: int) -> dict:
    pages = select(Page.id).where(Page.user_id == uid)
    agents = select(Agent.id).where(Agent.user_id == uid)
    posts = select(Post.id).where(Post.page_id.in_(pages))
    drafts = select(Draft.id).where(Draft.page_id.in_(pages))
    return {
        User: User.id == uid, Page: Page.user_id == uid, Agent: Agent.user_id == uid,
        AuthSession: AuthSession.user_id == uid, EngagementTask: EngagementTask.user_id == uid,
        Job: Job.user_id == uid, ReplyAttempt: ReplyAttempt.user_id == uid,
        SecurityEvent: SecurityEvent.user_id == uid, AlertAcknowledgement: AlertAcknowledgement.user_id == uid,
        GenerationUsage: GenerationUsage.user_id == uid,
        GenerationLease: GenerationLease.user_id == uid,
        Post: Post.page_id.in_(pages), Draft: Draft.page_id.in_(pages), PageMetric: PageMetric.page_id.in_(pages),
        Topic: Topic.agent_id.in_(agents), TopicSource: TopicSource.agent_id.in_(agents),
        MediaAsset: MediaAsset.agent_id.in_(agents), AgentActionLog: AgentActionLog.agent_id.in_(agents),
        Comment: Comment.post_id.in_(posts), Analytics: Analytics.post_id.in_(posts),
        DraftVariant: DraftVariant.draft_id.in_(drafts),
    }


def scope_session(db: Session, user_id: int) -> None:
    db.info["tenant_id"] = int(user_id)


@event.listens_for(Session, "do_orm_execute")
def _filter_ownership(execute_state) -> None:
    uid = execute_state.session.info.get("tenant_id")
    if uid is None:
        return
    execute_state.statement = execute_state.statement.options(*[
        with_loader_criteria(model, criterion, include_aliases=True)
        for model, criterion in _criteria(uid).items()
    ])


@event.listens_for(Session, "before_flush")
def _check_ownership(db: Session, _context, _instances) -> None:
    uid = db.info.get("tenant_id")
    if uid is None:
        return
    criteria = _criteria(uid)
    parents = {"agent_id": Agent, "page_id": Page, "post_id": Post, "draft_id": Draft, "source_id": TopicSource}
    for obj in set(db.new) | set(db.dirty) | set(db.deleted):
        if hasattr(obj, "user_id") and obj.user_id != uid:
            raise HTTPException(403, "Resource does not belong to the signed-in user")
        if isinstance(obj, User) and obj.id != uid:
            raise HTTPException(403, "Resource does not belong to the signed-in user")
        for attr, parent in parents.items():
            parent_id = getattr(obj, attr, None)
            if parent_id is None:
                continue
            # Core connection queries avoid the session identity map and autoflush.
            owned = db.connection().execute(select(parent.id).where(parent.id == parent_id, criteria[parent])).first()
            if not owned:
                raise HTTPException(404, "Parent resource not found")
