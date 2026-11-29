from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import anyio
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import backend.models
from backend import publishing
from backend.models.base import Base
from backend.models.user import User
from backend.models.page import Page
from backend.models.agent import Agent
from backend.models.post import Post
from backend.models.comment import Comment
from backend.models.topic import Topic
from backend.integrations.facebook.results import FacebookAPIError, decode_result
from backend.integrations.facebook.mcp_client import FacebookMCPClient, FacebookMCPConfig
from backend.engagement.comment_intelligence import pipeline
from backend.engagement.comment_intelligence.publishing import publish_comment_reply


class PublishingTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.factory()
        user = User(email="audit@local", password="unused")
        self.db.add(user)
        self.db.flush()
        self.page = Page(user_id=user.id, platform="facebook", page_id="page-1", access_token="fake")
        self.db.add(self.page)
        self.db.flush()
        self.agent = Agent(user_id=user.id, page_id=self.page.id, name="Test", guardrails={"preview_mode": True}, auto_reply_enabled=True, max_replies_per_hour=1)
        self.db.add(self.agent)
        self.db.commit()
        self.client = MagicMock()
        self.client.post_to_facebook = AsyncMock(return_value={"id": "fb-post"})
        self.client.post_carousel_to_facebook = AsyncMock(return_value={"id": "fb-carousel"})
        self.client.reply_to_comment = AsyncMock(return_value={"id": "fb-reply"})
        self.patchers = [patch.object(publishing, "SessionLocal", self.factory), patch.object(publishing, "build_facebook_mcp_client", return_value=self.client)]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self):
        for patcher in self.patchers:
            patcher.stop()
        self.db.close()
        self.engine.dispose()

    def post(self, **overrides):
        values = dict(agent_id=self.agent.id, page_id=self.page.id, content="Valid content", approved=True, post_status="queued")
        values.update(overrides)
        post = Post(**values)
        self.db.add(post)
        self.db.commit()
        return post

    def stored(self, post):
        self.db.expire_all()
        return self.db.get(Post, post.id)

    def test_rejects_unapproved_canceled_and_published(self):
        for values in ({"approved": False}, {"post_status": "canceled"}, {"post_status": "published", "platform_post_id": "already"}):
            self.assertTrue(publishing.publish_prepared_post(self.post(**values).id)["skipped"])
        self.client.post_to_facebook.assert_not_called()

    def test_success_is_sent_only_once(self):
        post = self.post()
        self.assertTrue(publishing.publish_prepared_post(post.id)["ok"])
        self.assertTrue(publishing.publish_prepared_post(post.id)["skipped"])
        self.assertEqual(self.client.post_to_facebook.await_count, 1)
        self.assertEqual(self.stored(post).platform_post_id, "fb-post")

    def test_pausing_stops_scheduled_sends_but_allows_explicit_publish_now(self):
        self.agent.status = 'paused'
        self.db.commit()
        scheduled = self.post(scheduled_time=datetime.now(timezone.utc) - timedelta(minutes=1))
        manual = self.post()
        self.assertTrue(publishing.publish_prepared_post(scheduled.id)['skipped'])
        self.assertEqual(self.stored(scheduled).post_status, 'scheduled')
        self.assertTrue(publishing.publish_prepared_post(manual.id)['ok'])
        self.client.post_to_facebook.assert_awaited_once_with(manual.content)

    def test_queued_posts_wait_for_known_bad_credentials_to_be_replaced(self):
        self.page.credential_issue_at = datetime.now(timezone.utc)
        self.db.commit()
        post = self.post()
        self.assertTrue(publishing.publish_prepared_post(post.id)['skipped'])
        self.assertEqual(self.stored(post).post_status, 'queued')
        self.client.post_to_facebook.assert_not_called()

    def test_interrupted_send_is_reconciled_even_when_agent_is_paused(self):
        post = self.post(post_status="publishing", publish_started_at=datetime.now(timezone.utc) - timedelta(hours=1))
        self.agent.status = "paused"
        self.db.commit()
        publishing.dispatch_due_posts(user_id=self.agent.user_id)
        self.assertEqual(self.stored(post).post_status, "uncertain")
        self.client.post_to_facebook.assert_not_called()

    def test_manual_reconciliation_links_a_confirmed_facebook_post(self):
        from backend.api.routes.posts import reconcile_post
        from backend.api.schemas.post import PostReconcileRequest
        post = self.post(post_status="uncertain")
        result = reconcile_post(post.id, PostReconcileRequest(outcome="published", checked_on_facebook=True,
                               platform_post_id="confirmed-fb-id"), db=self.db)
        self.assertEqual(result["post_status"], "published")
        self.assertEqual(self.stored(post).platform_post_id, "confirmed-fb-id")
        self.client.post_to_facebook.assert_not_called()

    def test_confirmed_unsent_reconciliation_requires_new_approval(self):
        from backend.api.routes.posts import reconcile_post
        from backend.api.schemas.post import PostReconcileRequest
        from fastapi import HTTPException
        post = self.post(post_status="uncertain")
        result = reconcile_post(post.id, PostReconcileRequest(outcome="not_published", checked_on_facebook=True), db=self.db)
        self.assertEqual(result["post_status"], "draft")
        self.assertFalse(self.stored(post).approved)
        with self.assertRaises(HTTPException):
            reconcile_post(post.id, PostReconcileRequest(outcome="not_published", checked_on_facebook=True), db=self.db)
        self.client.post_to_facebook.assert_not_called()

    def test_graph_error_is_failed_not_published(self):
        post = self.post()
        self.client.post_to_facebook.return_value = {"ok": False, "error": {"code": 190}}
        self.assertFalse(publishing.publish_prepared_post(post.id)["ok"])
        self.assertEqual(self.stored(post).post_status, "failed")
        self.assertIsNone(self.stored(post).platform_post_id)

    def test_network_ambiguity_is_not_automatically_retried(self):
        post = self.post()
        self.client.post_to_facebook.side_effect = TimeoutError("unknown response")
        self.assertEqual(publishing.publish_prepared_post(post.id)["status"], "uncertain")
        self.assertTrue(publishing.publish_prepared_post(post.id)["skipped"])
        self.assertEqual(self.client.post_to_facebook.await_count, 1)

    def test_queued_outbox_is_retried_after_broker_failure(self):
        post = self.post(post_status="scheduled", scheduled_time=datetime.now(timezone.utc) - timedelta(minutes=1))
        with patch.object(publishing, "dispatch_post", return_value=False):
            self.assertEqual(publishing.dispatch_due_posts()["enqueued"], 0)
        self.assertEqual(self.stored(post).post_status, "queued")
        with patch.object(publishing, "dispatch_post", return_value=True) as dispatch:
            self.assertEqual(publishing.dispatch_due_posts()["enqueued"], 1)
            dispatch.assert_called_once_with(post.id)

    def test_carousel_sends_all_slides(self):
        post = self.post(content_type="carousel_post", media_urls=["https://example.invalid/1.png", "https://example.invalid/2.png"])
        self.assertTrue(publishing.publish_prepared_post(post.id)["ok"])
        self.client.post_carousel_to_facebook.assert_awaited_once_with(post.media_urls, post.content)

    def test_count_wrappers_and_graph_rejection(self):
        client = FacebookMCPClient(FacebookMCPConfig(python="unused", server_path="unused", access_token="fake", page_id="fake"))
        with patch.object(client, "_call_tool", AsyncMock(return_value={"result": 7})):
            self.assertEqual(anyio.run(client.get_page_fan_count), 7)
        with self.assertRaises(FacebookAPIError):
            decode_result({"ok": False, "error": {"code": 190}})

    def test_reply_respects_disabled_ignored_and_hourly_quota(self):
        post = self.post(post_status="published", platform_post_id="fb-post")
        comment = Comment(post_id=post.id, comment_id="comment-1", content="How?", reply_status="pending")
        self.db.add(comment)
        self.db.commit()
        self.agent.auto_reply_enabled = False
        self.assertFalse(publish_comment_reply(db=self.db, agent=self.agent, page=self.page, post=post, comment=comment, text="hello"))
        self.agent.auto_reply_enabled = True
        comment.reply_status = "skipped"
        self.assertFalse(publish_comment_reply(db=self.db, agent=self.agent, page=self.page, post=post, comment=comment, text="hello"))
        comment.reply_status = "pending"
        self.db.commit()
        with patch("backend.engagement.comment_intelligence.publishing.build_facebook_mcp_client", return_value=self.client):
            self.assertTrue(publish_comment_reply(db=self.db, agent=self.agent, page=self.page, post=post, comment=comment, text="hello"))
            other = Comment(post_id=post.id, comment_id="comment-2", content="How?", reply_status="pending")
            self.db.add(other)
            self.db.commit()
            self.assertFalse(publish_comment_reply(db=self.db, agent=self.agent, page=self.page, post=post, comment=other, text="hello"))
        self.assertEqual(self.client.reply_to_comment.await_count, 1)

    def test_ingestion_excludes_own_comments_and_known_reply_ids(self):
        post = self.post(post_status="published", platform_post_id="fb-post")
        self.db.add(Comment(post_id=post.id, comment_id="original", content="Hi", reply_status="replied", platform_reply_id="own-reply"))
        self.db.commit()
        self.client.get_post_comments = AsyncMock(return_value={"data": [
            {"id": "page-comment", "message": "own", "from": {"id": "page-1"}},
            {"id": "own-reply", "message": "known reply"},
            {"id": "audience", "message": "How?", "from": {"id": "user-1"}},
        ]})
        with patch.object(pipeline, "build_facebook_mcp_client", return_value=self.client):
            self.assertEqual(pipeline.fetch_and_store_comments(db=self.db, post=post, page=self.page), 1)

    def test_story_text_is_not_overwritten_and_slot_is_not_duplicated(self):
        from backend.workers import tasks
        topic = Topic(agent_id=self.agent.id, title="A topic", status="new")
        self.db.add(topic)
        self.agent.content_mix = {"story": 100}
        self.db.commit()
        slot = datetime.now(timezone.utc) + timedelta(minutes=1)
        bundle = SimpleNamespace(selected=[topic], bundle_text="topic", claimed_selected_ids=[topic.id])
        engine = MagicMock()
        engine.generate.return_value = SimpleNamespace(output={"story_text": "The story text"})
        media = MagicMock()
        media.generate.return_value = SimpleNamespace(url="/media-files/story.png")
        with patch.object(tasks, "SessionLocal", self.factory), patch.object(tasks, "ContentGenerationEngine", return_value=engine), patch.object(tasks, "MediaGenerationEngine", return_value=media), patch.object(tasks, "compute_next_slots", return_value=[slot]), patch("backend.topics.service.claim_and_bundle_latest", return_value=bundle):
            self.assertEqual(tasks.ensure_scheduled_queue(agent_id=self.agent.id)["created"], 1)
            self.assertEqual(tasks.ensure_scheduled_queue(agent_id=self.agent.id)["created"], 0)
        generated = self.db.query(Post).filter(Post.generation_key.isnot(None)).one()
        self.assertEqual(generated.content, "The story text")
        self.assertEqual(generated.content_type, "story_image")

    def test_stale_editor_cannot_overwrite_publishing_claim(self):
        from backend.api.routes.posts import _commit_edit
        from fastapi import HTTPException
        post = self.post()
        post.content = "stale editor changes"
        other = self.factory()
        other.query(Post).filter(Post.id == post.id).update({Post.post_status: "publishing"})
        other.commit()
        other.close()
        with self.assertRaises(HTTPException) as caught:
            _commit_edit(self.db, post, "queued")
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self.stored(post).post_status, "publishing")
        self.assertEqual(self.stored(post).content, "Valid content")

    def test_strategy_uses_stored_samples_and_adjusts_at_most_daily(self):
        from backend.agents import workflow
        self.agent.content_mix = {"text": 50, "meme": 50}
        self.db.commit()
        for kind, score in (("text_post", 0.10), ("meme_post", 0.02)):
            for _ in range(3):
                self.post(content_type=kind, engagement_score=score, post_status="published", published_time=datetime.now(timezone.utc))
        with patch.object(workflow, "SessionLocal", self.factory):
            result = workflow.analyze_and_adjust({"agent_id": self.agent.id})
            first = result["adjustments"]["content_mix"]
            workflow.analyze_and_adjust({"agent_id": self.agent.id})
        self.db.expire_all()
        self.assertGreater(first["text"], 50)
        self.assertLessEqual(first["text"], 60.00001)
        self.assertAlmostEqual(sum(first.values()), 100)
        self.assertEqual(self.agent.content_mix, first)


if __name__ == "__main__":
    unittest.main()
