import os
os.environ.setdefault("ENV_FILE", "__test_no_env__")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("CELERY_ALWAYS_EAGER", "true")
os.environ.setdefault("AUTO_MIGRATE", "false")

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import backend.models
from backend.api.routes.jobs import router
from backend.jobs import dispatch_job, recover_jobs, run_job
from backend.models.agent import Agent
from backend.models.auth_session import AuthSession
from backend.models.base import Base
from backend.models.operations import Job
from backend.models.page import Page
from backend.models.user import User
from backend.security.auth import require_user, token_digest


class GenerationJobTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(self.engine, autoflush=False)
        with self.sessions() as db:
            db.add_all([User(id=1, email="one@test.local", password="unused"), User(id=2, email="two@test.local", password="unused")])
            db.flush()
            db.add_all([Page(id=1, user_id=1, platform="facebook", page_id="one", access_token="unused"), Page(id=2, user_id=2, platform="facebook", page_id="two", access_token="unused")])
            db.flush()
            db.add_all([Agent(id=1, user_id=1, page_id=1, name="one"), Agent(id=2, user_id=2, page_id=2, name="two")])
            db.add(AuthSession(token_hash=token_digest("one-token"), user_id=1, expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
            db.commit()
        self.session_patch = patch("backend.db.session.SessionLocal", self.sessions)
        self.session_patch.start()
        self.dispatch_patch = patch("backend.api.routes.jobs.dispatch_job", return_value=False)
        self.dispatch = self.dispatch_patch.start()
        app = FastAPI()
        app.include_router(router, prefix="/jobs", dependencies=[Depends(require_user)])
        self.client = TestClient(app)
        self.client.headers["Authorization"] = "Bearer one-token"

    def tearDown(self):
        self.client.close()
        self.dispatch_patch.stop()
        self.session_patch.stop()
        self.engine.dispose()

    def submit(self, key="request-key-1", agent_id=1, topic="test"):
        return self.client.post("/jobs", json={"kind": "content", "payload": {"agent_id": agent_id, "spec": {"topic": topic}}, "idempotency_key": key})

    def test_accepted_job_and_idempotent_submission(self):
        first = self.submit()
        second = self.submit()
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(first.json()["status"], "queued")
        self.assertEqual(second.json()["id"], first.json()["id"])
        with self.sessions() as db:
            self.assertEqual(db.query(Job).count(), 1)
        self.assertEqual(self.submit(topic="different").status_code, 409)

    def test_validation_and_forged_agent_are_rejected_before_dispatch(self):
        self.assertEqual(self.submit(agent_id=2).status_code, 404)
        bad = self.client.post("/jobs", json={"kind": "not-real", "payload": {}})
        self.assertEqual(bad.status_code, 422)
        large = self.client.post("/jobs", json={"kind": "content", "payload": {"agent_id": 1, "spec": {"topic": "x" * (512 * 1024)}}})
        self.assertEqual(large.status_code, 413)
        vision = self.client.post("/jobs", json={"kind": "vision", "payload": {"image_url": "https://example.com/a.png", "image_b64": "AAAA"}})
        self.assertEqual(vision.status_code, 422)
        self.dispatch.assert_not_called()

    def test_provider_admin_boundary_is_preserved(self):
        response = self.client.post("/jobs", json={"kind": "veo_generate", "payload": {"prompt": "test"}})
        self.assertEqual(response.status_code, 403)
        self.dispatch.assert_not_called()

    def test_cross_tenant_get_list_and_cancel_are_hidden(self):
        with self.sessions() as db:
            other = Job(user_id=2, kind="content", payload={"agent_id": 2}, fingerprint="unused")
            db.add(other); db.commit(); job_id = other.id
        self.assertEqual(self.client.get(f"/jobs/{job_id}").status_code, 404)
        self.assertEqual(self.client.post(f"/jobs/{job_id}/cancel").status_code, 404)
        self.assertEqual(self.client.get("/jobs").json()["items"], [])
        with self.sessions() as db:
            self.assertEqual(db.get(Job, job_id).status, "queued")

    def test_cancel_before_claim_is_idempotent_and_worker_skips_it(self):
        job_id = self.submit().json()["id"]
        self.assertEqual(self.client.post(f"/jobs/{job_id}/cancel").json()["status"], "canceled")
        self.assertEqual(self.client.post(f"/jobs/{job_id}/cancel").status_code, 200)
        with patch("backend.jobs._run") as provider:
            self.assertTrue(run_job(job_id)["skipped"])
            provider.assert_not_called()

    def test_mocked_execution_is_durable_and_not_replayed(self):
        job_id = self.submit().json()["id"]
        with patch("backend.jobs._run", return_value={"output": {"body": "saved"}}) as provider:
            self.assertTrue(run_job(job_id)["ok"])
            self.assertTrue(run_job(job_id)["skipped"])
            provider.assert_called_once()
        result = self.client.get(f"/jobs/{job_id}").json()
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["progress"], 100)
        self.assertEqual(result["result"]["output"]["body"], "saved")

    def test_running_job_cannot_be_canceled(self):
        job_id = self.submit().json()["id"]
        with self.sessions() as db:
            job = db.get(Job, job_id); job.status = "running"; db.commit()
        self.assertEqual(self.client.post(f"/jobs/{job_id}/cancel").status_code, 409)

    def test_account_concurrency_defers_claim_without_provider_call(self):
        job_id = self.submit().json()["id"]
        with self.sessions() as db:
            for i in range(2):
                db.add(Job(user_id=1, kind="content", payload={}, fingerprint="test", status="running", started_at=datetime.now(timezone.utc)))
            db.commit()
        with patch("backend.jobs._run") as provider:
            self.assertTrue(run_job(job_id)["queued"])
            provider.assert_not_called()
        self.assertEqual(self.client.get(f"/jobs/{job_id}").json()["status"], "queued")

    def test_account_pending_queue_is_bounded(self):
        with self.sessions() as db:
            db.add_all([Job(user_id=1, kind="content", payload={}, fingerprint="test") for _ in range(20)])
            db.commit()
        self.assertEqual(self.submit().status_code, 429)
        self.dispatch.assert_not_called()

    def test_broker_failure_keeps_queued_outbox_and_recovery_dispatches(self):
        job_id = self.submit().json()["id"]
        with patch("backend.workers.jobs.execute_job.apply_async", side_effect=RuntimeError("broker offline")):
            self.assertFalse(dispatch_job(job_id))
        with self.sessions() as db:
            self.assertEqual(db.get(Job, job_id).status, "queued")
        with patch("backend.jobs.dispatch_job", return_value=True) as dispatch:
            result = recover_jobs()
            self.assertEqual(result["dispatched"], 1)
            dispatch.assert_called_once_with(job_id)

    def test_lost_worker_is_finalized_without_paid_retry(self):
        with self.sessions() as db:
            job = Job(user_id=1, kind="content", payload={}, fingerprint="test", status="running", started_at=datetime.now(timezone.utc) - timedelta(minutes=13))
            db.add(job); db.commit(); job_id = job.id
        with patch("backend.jobs.dispatch_job") as dispatch:
            self.assertEqual(recover_jobs()["interrupted"], 1)
            dispatch.assert_not_called()
        with self.sessions() as db:
            job = db.get(Job, job_id)
            self.assertEqual(job.status, "failed")
            self.assertIn("unknown", job.error)

    def test_exception_details_are_redacted_and_not_retried(self):
        job_id = self.submit().json()["id"]
        with patch("backend.jobs._run", side_effect=RuntimeError("secret-api-key-do-not-store")) as provider:
            self.assertFalse(run_job(job_id)["ok"])
            self.assertTrue(run_job(job_id)["skipped"])
            provider.assert_called_once()
        job = self.client.get(f"/jobs/{job_id}").json()
        self.assertNotIn("secret-api-key", job["error"])
        self.assertIn("RuntimeError", job["error"])

    def test_worker_rechecks_agent_ownership(self):
        job_id = self.submit().json()["id"]
        with self.sessions() as db:
            agent = db.get(Agent, 1); agent.user_id = 2; db.commit()
        # No provider is called after a resource has moved to a different tenant.
        with patch("backend.api.routes.content.generate_content") as provider:
            self.assertFalse(run_job(job_id)["ok"])
            provider.assert_not_called()
        self.assertEqual(self.client.get(f"/jobs/{job_id}").json()["status"], "failed")


if __name__ == "__main__": unittest.main()
