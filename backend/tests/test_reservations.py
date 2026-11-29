from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import backend.models
from backend.models.base import Base
from backend.models.user import User
from backend.models.page import Page
from backend.models.agent import Agent
from backend.models.post import Post
from backend.models.topic import Topic
from backend.workers import tasks


class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.factory()
        self.user = User(email="one@invalid", password="x")
        self.other = User(email="two@invalid", password="x")
        self.db.add_all([self.user, self.other])
        self.db.flush()
        self.agents = []
        for user in (self.user, self.other):
            page = Page(user_id=user.id, platform="facebook", page_id=str(user.id), access_token="fake")
            self.db.add(page)
            self.db.flush()
            agent = Agent(user_id=user.id, page_id=page.id, name="test", content_mix={"text": 100})
            self.db.add(agent)
            self.agents.append(agent)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_scheduled_orchestrator_fans_out_only_the_requested_account(self):
        for agent in self.agents:
            agent.status = 'active'
        self.db.commit()
        with patch.object(tasks, 'SessionLocal', self.factory), patch.object(tasks, 'group') as group:
            group.return_value.apply_async.return_value.id = 'fixture-group'
            result = tasks.orchestrator_tick(user_id=self.user.id)
        self.assertEqual(result, {'ok': True, 'agent_count': 1, 'group_id': 'fixture-group'})

    def test_expired_cleanup_is_scoped_and_preserves_ids(self):
        old = datetime.now(timezone.utc) - timedelta(hours=1)
        rows = [Post(agent_id=a.id, page_id=a.page_id, content="[Generating]", post_status="generating", publish_started_at=old, generation_key=str(a.id)) for a in self.agents]
        self.db.add_all(rows)
        self.db.commit()
        with patch.object(tasks, "SessionLocal", self.factory), patch.object(tasks, "ContentGenerationEngine"), patch.object(tasks, "MediaGenerationEngine"):
            tasks.ensure_scheduled_queue(user_id=self.user.id, buffer_posts=0)
        self.db.expire_all()
        self.assertEqual(self.db.get(Post, rows[0].id).post_status, "failed")
        self.assertIsNone(self.db.get(Post, rows[0].id).generation_key)
        self.assertEqual(self.db.get(Post, rows[0].id).content, "")
        self.assertEqual(self.db.get(Post, rows[1].id).post_status, "generating")
        self.assertEqual(self.db.query(Post).count(), 2)

    def test_topic_claim_recovery_and_old_owner_cannot_release_new_lease(self):
        from backend.topics.service import claim_next_topic, claim_topic_batch, recover_expired_topic_claims, release_topics, mark_topics_used
        old = datetime.now(timezone.utc) - timedelta(hours=1)
        topic = Topic(agent_id=self.agents[0].id, title="Interrupted", status="claimed", claimed_at=old)
        unrelated = Topic(agent_id=self.agents[1].id, title="Other tenant", status="claimed", claimed_at=old)
        self.db.add_all([topic, unrelated])
        self.db.commit()
        self.assertEqual(recover_expired_topic_claims(db=self.db, user_id=self.user.id), 1)
        self.db.expire_all()
        self.assertEqual(unrelated.status, "claimed")
        first_owner = self.factory()
        second_owner = self.factory()
        try:
            first = claim_next_topic(db=first_owner, agent_id=self.agents[0].id)
            self.assertEqual(first.id, topic.id)
            self.assertIsNotNone(first.claimed_at)
            with self.factory() as session:
                session.query(Topic).filter(Topic.id == topic.id).update({Topic.claimed_at: old})
                session.commit()
            replacements = claim_topic_batch(db=second_owner, agent_id=self.agents[0].id)
            self.assertEqual([row.id for row in replacements], [topic.id])
            self.assertEqual(release_topics(db=first_owner, topic_ids=[topic.id]), 0)
            self.assertEqual(mark_topics_used(db=first_owner, topic_ids=[topic.id]), 0)
            self.assertEqual(mark_topics_used(db=second_owner, topic_ids=[topic.id]), 1)
            self.db.expire_all()
            self.assertEqual(topic.status, "used")
            self.assertIsNone(topic.claimed_at)
        finally:
            first_owner.close()
            second_owner.close()

    def test_expired_worker_cannot_finalize_replacement_reservation(self):
        agent = self.agents[0]
        topic = Topic(agent_id=agent.id, title="Topic", status="claimed")
        self.db.add(topic)
        self.db.commit()
        slot = datetime.now(timezone.utc) + timedelta(minutes=1)
        bundle = SimpleNamespace(selected=[topic], bundle_text="Topic", claimed_selected_ids=[topic.id])
        engine = MagicMock()
        replacement_ids = []
        def expire_lease(**kwargs):
            with self.factory() as session:
                old = session.query(Post).filter(Post.post_status == "generating").one()
                key = old.generation_key
                old.generation_key = None
                old.post_status = "failed"
                session.flush()
                new = Post(agent_id=agent.id, page_id=agent.page_id, content="replacement", generation_key=key, post_status="generating", publish_started_at=datetime.now(timezone.utc), scheduled_time=slot)
                session.add(new)
                session.commit()
                replacement_ids.append(new.id)
            return SimpleNamespace(output={"body": "old worker content"})
        engine.generate.side_effect = expire_lease
        with patch.object(tasks, "SessionLocal", self.factory), patch.object(tasks, "ContentGenerationEngine", return_value=engine), patch.object(tasks, "MediaGenerationEngine"), patch.object(tasks, "compute_next_slots", return_value=[slot]), patch("backend.topics.service.claim_and_bundle_latest", return_value=bundle):
            result = tasks.ensure_scheduled_queue(agent_id=agent.id)
        self.assertEqual(result["created"], 0)
        self.db.expire_all()
        replacement = self.db.get(Post, replacement_ids[0])
        self.assertEqual(replacement.post_status, "generating")
        self.assertEqual(replacement.content, "replacement")
