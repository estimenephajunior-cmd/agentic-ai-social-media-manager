from __future__ import annotations

import os
os.environ.setdefault("ENV_FILE", "__test_no_env__")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("CELERY_ALWAYS_EAGER", "true")

from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import MagicMock, patch

from fastapi import Response
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

import backend.models
from backend.models.base import Base
from backend.models.agent import Agent
from backend.models.user import User
from backend.models.page import Page
from backend.models.post import Post
from backend.models.comment import Comment
from backend.models.page_metric import PageMetric
from backend.models.analytics import Analytics
from backend.models import draft, draft_variant, engagement_task, agent_action_log
from backend.analytics.queries import follower_growth_over_time, engagement_rate_per_post
from backend.api.routes.dashboard import overview
from backend.api.routes.health import health
from backend.db import migrate
from backend.workers.celery_app import build_beat_schedule


class DeploymentAnalyticsTests(TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.user = User(email="owner@test.invalid", password="hashed")
        self.db.add(self.user)
        self.db.flush()
        self.page = Page(user_id=self.user.id, platform="facebook", page_id="test", access_token="encrypted")
        self.db.add(self.page)
        self.db.flush()
        self.agent = Agent(user_id=self.user.id, page_id=self.page.id, name="test")
        self.db.add(self.agent)
        self.db.flush()
        self.post = Post(agent_id=self.agent.id, page_id=self.page.id, content="text", post_status="published", published_time=datetime.now(timezone.utc))
        self.db.add(self.post)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_sqlite_follower_dates_and_tenant_filter(self):
        self.db.add(PageMetric(page_id=self.page.id, fan_count=10))
        self.db.commit()
        rows = follower_growth_over_time(db=self.db, page_id=self.page.id, user_id=self.user.id)
        self.assertEqual(rows[0]["fan_count"], 10)
        self.assertEqual(rows[0]["day"], datetime.now(timezone.utc).date().isoformat())
        self.assertEqual(follower_growth_over_time(db=self.db, page_id=self.page.id, user_id=999), [])
        self.assertEqual(engagement_rate_per_post(db=self.db, user_id=999), [])

    def test_followers_and_likes_stay_distinct_and_use_latest_sample(self):
        now = datetime.now(timezone.utc).replace(hour=12)
        self.db.add_all([
            PageMetric(page_id=self.page.id, fan_count=12, followers_count=55, timestamp=now - timedelta(hours=1)),
            PageMetric(page_id=self.page.id, fan_count=11, followers_count=54, timestamp=now),
        ])
        self.db.commit()
        self.assertEqual(follower_growth_over_time(db=self.db, page_id=self.page.id)[0]['fan_count'], 11)
        self.assertEqual(follower_growth_over_time(db=self.db, page_id=self.page.id, followers=True)[0]['followers_count'], 54)

    def test_reply_today_uses_reply_time_not_creation_time(self):
        now = datetime.now(timezone.utc)
        self.db.add(Comment(post_id=self.post.id, comment_id="old", content="question", reply_status="replied", created_at=now-timedelta(days=2), replied_at=now))
        self.db.add(Comment(post_id=self.post.id, comment_id="new", content="question", reply_status="replied", created_at=now, replied_at=now-timedelta(days=2)))
        self.db.commit()
        result = overview(user_id=self.user.id, db=self.db)
        self.assertEqual(result["comments_replied_today"], 1)

    def test_fresh_sqlite_migrations_are_repeatable(self):
        fresh = create_engine("sqlite:///:memory:")
        try:
            with patch.object(migrate, "engine", fresh):
                migrate.run_migrations()
                migrate.run_migrations()
            columns = {c["name"] for c in inspect(fresh).get_columns("posts")}
            self.assertTrue({"media_urls", "publish_started_at", "generation_key"}.issubset(columns))
            with Session(fresh) as db:
                self.assertEqual(db.query(User).count(), 0)
        finally:
            fresh.dispose()

    def test_postgres_creates_base_tables_before_additive_updates(self):
        fake_engine = MagicMock()
        fake_engine.dialect.name = "postgresql"
        conn = fake_engine.begin.return_value.__enter__.return_value
        calls = []
        conn.dialect.name = 'postgresql'
        conn.execute.side_effect = lambda stmt, *args: calls.append(str(stmt))
        with patch.object(migrate, "engine", fake_engine), patch.object(Base.metadata, "create_all", side_effect=lambda **kwargs: calls.append("CREATE_BASE")):
            migrate.run_migrations()
        self.assertIn("pg_advisory_xact_lock", calls[0])
        self.assertLess(calls.index("CREATE_BASE"), next(i for i, value in enumerate(calls) if "CREATE UNIQUE INDEX" in value))

    def test_modes_do_not_schedule_duplicate_generation_paths(self):
        active = [v["task"] for v in build_beat_schedule(True).values()]
        separate = [v["task"] for v in build_beat_schedule(False).values()]
        self.assertIn("orchestrator.tick", active)
        self.assertNotIn("scheduler.tick", active)
        self.assertIn("scheduler.tick", separate)
        self.assertNotIn("orchestrator.tick", separate)
        self.assertIn("post_scheduler_worker.tick", active)
        self.assertIn("post_scheduler_worker.tick", separate)

    def test_readiness_returns_503_and_hides_connection_strings(self):
        from backend.api.routes import health as health_route
        response = Response()
        fake_engine = MagicMock()
        fake_engine.connect.side_effect = RuntimeError("secret-database-url")
        with patch.object(health_route, "engine", fake_engine):
            result = health(response)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn("redis_url", result)
        self.assertNotIn("secret", str(result))
