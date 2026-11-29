import csv
import io
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

os.environ.setdefault("ENV_FILE", "__test_no_env__")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("CELERY_ALWAYS_EAGER", "true")
os.environ.setdefault("AUTO_MIGRATE", "false")

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.main import create_app
from backend.dev.heartbeat import _record_periodic_pulse
from backend.integrations.facebook.results import FacebookCredentialError
from backend.integrations.facebook.service import _decode_graph_write
from backend.models.agent import Agent
from backend.models.analytics import Analytics
from backend.models.auth_session import AuthSession
from backend.models.base import Base
from backend.models.operations import WorkerPulse
from backend.models.page import Page
from backend.models.post import Post
from backend.models.user import User
from backend.security.auth import token_digest
from config.settings import settings


class OperationsTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(engine, autoflush=False)
        self.now = datetime(2026, 11, 28, 18, tzinfo=timezone.utc)
        for target in ("backend.db.session.SessionLocal", "backend.api.routes.auth.SessionLocal"):
            patcher = patch(target, self.sessions)
            patcher.start()
            self.addCleanup(patcher.stop)
        with self.sessions() as db:
            for owner_id in (1, 2):
                db.add(User(id=owner_id, email=f"fixture-{owner_id}@example.test", password="unused", timezone="America/New_York"))
                db.flush()
                db.add(Page(id=owner_id, user_id=owner_id, platform="facebook", page_id=f"fixture-{owner_id}",
                            page_name=f"Fixture Page {owner_id}", access_token=f"fixture-encrypted-{owner_id}"))
                db.flush()
                db.add(Agent(id=owner_id, user_id=owner_id, page_id=owner_id, name=f"Agent {owner_id}", status="active" if owner_id == 1 else "paused"))
                db.add(AuthSession(user_id=owner_id, token_hash=token_digest(f"fixture-operations-{owner_id}"),
                                   expires_at=datetime.now(timezone.utc) + timedelta(minutes=30)))
                db.flush()
                db.add(Post(id=owner_id, agent_id=owner_id, page_id=owner_id, content="=1+1", content_type="text",
                            post_status="published", published_time=self.now))
                db.flush()
                db.add(Analytics(post_id=owner_id, likes=9, comments=1, shares=0, impressions=100, engagement_rate=0.1,
                                 timestamp=self.now + timedelta(minutes=1)))
            db.add(Post(id=3, agent_id=1, page_id=1, content="Future", content_type="text",
                        post_status="scheduled", scheduled_time=self.now + timedelta(days=1)))
            db.commit()
        self.client = TestClient(create_app())
        self.addCleanup(self.client.close)
        self.one = {"Authorization": "Bearer fixture-operations-1"}
        self.two = {"Authorization": "Bearer fixture-operations-2"}

    def test_filters_apply_to_the_same_scoped_event(self):
        query = {"page_id": 1, "agent_id": 1, "kind": "post", "status": "published", "from_iso": self.now.isoformat()}
        response = self.client.get("/operations/activity", params=query, headers=self.one)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["target_id"] for row in response.json()["items"]], ["1"])
        self.assertEqual(self.client.get("/operations/activity", params={**query, "to_iso": self.now.isoformat()}, headers=self.one).status_code, 422)
        self.assertEqual(self.client.get("/operations/activity", params={**query, "page_id": 2}, headers=self.one).json()["items"], [])
        self.assertEqual(self.client.get("/operations/filters", headers=self.one).json()["pages"], [{"id": 1, "name": "Fixture Page 1"}])

    def test_durable_worker_alert_is_account_eligible_and_resolves_on_pulse(self):
        old = datetime.now(timezone.utc) - timedelta(minutes=20)
        with self.sessions() as db:
            db.add(WorkerPulse(name="post_scheduler_worker.tick", seen_at=old))
            db.commit()
        with patch.object(settings, "celery_always_eager", False):
            response = self.client.get("/operations/alerts", params={"kind": "worker"}, headers=self.one)
            self.assertEqual(response.status_code, 200, response.text)
            rows = response.json()["items"]
            self.assertEqual(len(rows), 1)
            alert_url = f"/operations/alerts/{rows[0]['id']}/acknowledge"
            self.assertEqual(self.client.post(alert_url, headers=self.two).status_code, 404)
            self.assertEqual(self.client.post(alert_url, headers=self.one).status_code, 200)
            self.assertEqual(self.client.get("/operations/alerts?kind=worker&unacknowledged_only=true", headers=self.one).json()["items"], [])
            _record_periodic_pulse("post_scheduler_worker.tick", datetime.now(timezone.utc))
            self.assertEqual(self.client.get("/operations/alerts?kind=worker", headers=self.one).json()["items"], [])

    def test_confirmed_credential_failure_is_deduplicated_and_older_token_rejection_is_ignored(self):
        response = Mock(status_code=400)
        response.json.return_value = {"error": {"code": 190, "error_subcode": 463, "message": "fixture private provider details"}}
        transient = Mock(status_code=503)
        with self.assertRaisesRegex(RuntimeError, "could not be confirmed"):
            _decode_graph_write(transient, 1, "fixture-encrypted-1")
        self.assertEqual(self.client.get("/operations/alerts?kind=credential", headers=self.one).json()["items"], [])
        with self.assertRaises(FacebookCredentialError):
            _decode_graph_write(response, 1, "fixture-encrypted-1")
        result = self.client.get("/operations/alerts?kind=credential&page_id=1", headers=self.one)
        self.assertEqual(len(result.json()["items"]), 1)
        self.assertNotIn("fixture private provider details", result.text)
        self.assertEqual(self.client.get("/operations/alerts?kind=credential", headers=self.two).json()["items"], [])
        alert_id = result.json()["items"][0]["id"]
        self.assertEqual(self.client.post(f"/operations/alerts/{alert_id}/acknowledge", headers=self.one).status_code, 200)
        with self.assertRaises(FacebookCredentialError):
            _decode_graph_write(response, 1, "fixture-encrypted-1")
        self.assertEqual(self.client.get("/operations/alerts?kind=credential&unacknowledged_only=true", headers=self.one).json()["items"], [])
        with self.sessions() as db:
            page = db.get(Page, 1)
            page.access_token = "fixture-new-encrypted-token"
            page.credential_issue_at = None
            db.commit()
        with self.assertRaises(FacebookCredentialError):
            _decode_graph_write(response, 1, "fixture-encrypted-1")
        self.assertEqual(self.client.get("/operations/alerts?kind=credential", headers=self.one).json()["items"], [])

    def test_csv_retains_scope_and_provides_optional_report_context(self):
        response = self.client.get("/operations/export.csv", params={"include_metadata": "true", "status": "published", "page_id": 1}, headers=self.one)
        self.assertEqual(response.status_code, 200, response.text)
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["page"], "Fixture Page 1")
        self.assertEqual(row["content"], "'=1+1")
        self.assertEqual(row["published_time"], "2026-11-28T13:00:00-05:00")
        self.assertEqual(row["report_timezone"], "America/New_York")
        self.assertEqual(row["filter_status"], "published")
        self.assertIn("ratio", row["metric_definitions"])
        self.assertEqual(row["engagement_rate"], "0.1")
