import os
os.environ.setdefault("ENV_FILE", "__test_no_env__")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("CELERY_ALWAYS_EAGER", "true")
os.environ.setdefault("AUTO_MIGRATE", "false")

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import backend.models
from backend.models.base import Base
from backend.models.user import User
from backend.models.page import Page
from backend.models.agent import Agent
from backend.models.post import Post
from backend.models.comment import Comment
from backend.models.auth_session import AuthSession
from backend.security.auth import hash_password, verify_password, token_digest
from backend.security.tenant import scope_session
from backend.api.main import create_app


class AuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = "test-password-1234"
        cls.encoded = hash_password(cls.password)

    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(self.engine, autoflush=False)
        with self.sessions() as db:
            db.add_all([User(id=1, email="one@test.local", password=self.encoded), User(id=2, email="two@test.local", password=self.encoded)])
            db.flush()
            db.add_all([Page(id=1, user_id=1, platform="facebook", page_id="one", access_token="unused"), Page(id=2, user_id=2, platform="facebook", page_id="two", access_token="unused")])
            db.flush()
            db.add_all([Agent(id=1, user_id=1, page_id=1, name="one"), Agent(id=2, user_id=2, page_id=2, name="two")])
            db.flush()
            db.add_all([Post(id=1, agent_id=1, page_id=1, content="one"), Post(id=2, agent_id=2, page_id=2, content="two")])
            db.flush()
            db.add_all([Comment(id=1, post_id=1, comment_id="one", content="one"), Comment(id=2, post_id=2, comment_id="two", content="two")])
            db.commit()
        self.patches = [patch("backend.db.session.SessionLocal", self.sessions), patch("backend.api.routes.auth.SessionLocal", self.sessions)]
        for p in self.patches: p.start()
        self.client = TestClient(create_app())

    def tearDown(self):
        self.client.close()
        for p in self.patches: p.stop()
        self.engine.dispose()

    def sign_in(self):
        response = self.client.post("/auth/login", json={"email": "one@test.local", "password": self.password})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        return response

    def test_password_hash_never_accepts_plaintext(self):
        self.assertTrue(verify_password(self.password, self.encoded))
        self.assertFalse(verify_password("demo", "demo"))
        self.assertFalse(verify_password("incorrect", self.encoded))

    def test_auth_required_even_when_user_id_is_supplied(self):
        for path in ["/pages?user_id=1", "/posts", "/comments", "/analytics/top-posts"]:
            self.assertEqual(self.client.get(path).status_code, 401, path)

    def test_login_logout_and_revocation(self):
        self.sign_in()
        self.assertEqual(self.client.get("/auth/me").json()["id"], 1)
        cookie = self.client.cookies.get("agentic_session")
        with self.sessions() as db:
            self.assertIsNotNone(db.get(AuthSession, token_digest(cookie)))
            self.assertIsNone(db.get(AuthSession, cookie))
        self.assertEqual(self.client.post("/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": f"Bearer {cookie}"}).status_code, 401)

    def test_expired_session_rejected(self):
        with self.sessions() as db:
            db.add(AuthSession(token_hash=token_digest("expired"), user_id=1, expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
            db.commit()
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": "Bearer expired"}).status_code, 401)

    def test_tenant_reads_and_id_mutations(self):
        self.sign_in()
        self.assertEqual([p["id"] for p in self.client.get("/posts").json()], [1])
        self.assertEqual([p["id"] for p in self.client.get("/comments").json()], [1])
        self.assertEqual(self.client.patch("/posts/2", json={"content": "stolen"}).status_code, 404)
        self.assertEqual(self.client.patch("/agents/2", json={"status": "paused"}).status_code, 404)
        self.assertEqual(self.client.post("/agents/2/run-cycle").status_code, 404)
        self.assertEqual(self.client.get("/pages?user_id=2").json(), [])

    def test_forged_ownership_and_bulk_mutations(self):
        with self.sessions() as db:
            scope_session(db, 1)
            self.assertEqual(db.query(Post).filter(Post.id == 2).update({"content": "stolen"}), 0)
            self.assertEqual(db.query(Comment).filter(Comment.id == 2).delete(), 0)
            db.add(Page(user_id=2, platform="facebook", page_id="forged", access_token="unused"))
            with self.assertRaises(HTTPException): db.flush()

    def test_cross_tenant_parent_key_rejected(self):
        with self.sessions() as db:
            scope_session(db, 1)
            post = db.get(Post, 1)
            post.page_id = 2
            with self.assertRaises(HTTPException): db.flush()

    def test_cross_origin_login_rejected(self):
        response = self.client.post("/auth/login", json={"email": "one@test.local", "password": self.password}, headers={"Origin": "https://evil.invalid"})
        self.assertEqual(response.status_code, 403)

    def test_member_tick_dispatch_is_scoped_and_shared_provider_jobs_are_admin_only(self):
        self.sign_in()
        with patch("backend.api.routes.analytics.analytics_tick.delay") as dispatch:
            dispatch.return_value.id = "job"
            self.assertEqual(self.client.post("/analytics/tick").status_code, 200)
            dispatch.assert_called_once_with(user_id=1)
        self.assertEqual(self.client.post("/video/veo/generate", json={"prompt": "test"}).status_code, 403)
        self.assertEqual(self.client.get("/orchestrator/status").status_code, 403)

    def test_draft_approval_is_idempotent_and_survives_broker_failure(self):
        from backend.models.draft import Draft
        from backend.models.draft_variant import DraftVariant
        with self.sessions() as db:
            draft = Draft(agent_id=1, page_id=1, topic="test", content_type="text_post", status="pending")
            db.add(draft); db.flush()
            variant = DraftVariant(draft_id=draft.id, variant_index=0, content="Approved content")
            db.add(variant); db.commit()
            did, vid = draft.id, variant.id
        self.sign_in()
        with patch("backend.api.routes.drafts.dispatch_post", return_value=False) as dispatch:
            first = self.client.post(f"/drafts/{did}/approve", json={"variant_id": vid, "publish_now": True})
            self.assertEqual(first.status_code, 200, first.text)
            second = self.client.post(f"/drafts/{did}/approve", json={"variant_id": vid, "publish_now": True})
            self.assertTrue(second.json()["skipped"])
            self.assertEqual(dispatch.call_count, 1)
        with self.sessions() as db:
            posts = db.query(Post).filter(Post.content == "Approved content").all()
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0].post_status, "queued")


if __name__ == "__main__": unittest.main()
