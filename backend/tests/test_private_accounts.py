from datetime import datetime, timedelta, timezone
import tempfile
import time
import unittest
import hashlib
import hmac
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.main import create_app
from backend.engagement.comment_intelligence.publishing import recover_interrupted_replies
from backend.models.agent import Agent
from backend.models.analytics import Analytics
from backend.models.auth_session import AuthSession
from backend.models.base import Base
from backend.models.comment import Comment
from backend.models.operations import ReplyAttempt
from backend.models.page import Page
from backend.models.post import Post
from backend.models.user import User
from backend.scheduler.policy import ScheduleConfig, compute_next_slots
from backend.security.auth import hash_password, token_digest
from backend.security.mfa import code_at
from backend.security.quotas import generation_slot, reserve_generation
from config.settings import settings


class PrivateAccountTests(unittest.TestCase):
    password = 'fixture-password-2026'

    @classmethod
    def setUpClass(cls):
        cls.encoded = hash_password(cls.password)

    def setUp(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(engine, autoflush=False)
        with self.sessions() as db:
            now = datetime.now(timezone.utc)
            for uid in (1, 2):
                db.add(User(id=uid, email=f'owner{uid}@example.test', password=self.encoded, daily_text_limit=1))
                db.flush()
                db.add(Page(id=uid, user_id=uid, page_id=str(uid), platform='facebook', access_token='unused'))
                db.flush()
                db.add(Agent(id=uid, user_id=uid, page_id=uid, name=f'Agent {uid}'))
                db.add(AuthSession(token_hash=token_digest(f'fixture-token-{uid}'), user_id=uid, expires_at=now + timedelta(hours=1)))
                db.flush()
                db.add(Post(id=uid, agent_id=uid, page_id=uid, content='Fixture post'))
                db.flush()
                db.add(Comment(id=uid, post_id=uid, comment_id=str(uid), content='Fixture reply', reply_status='replying', reply_started_at=now - timedelta(hours=1)))
                db.flush()
                db.add(ReplyAttempt(user_id=uid, comment_id=uid))
            db.commit()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media = Path(media.name)
        for target in ('agent_1/quote_image/1.png', 'screenshots/agent_2/2.png'):
            path = self.media / target
            path.parent.mkdir(parents=True)
            path.write_bytes(b'fixture image bytes')
        for name in ('backend.db.session.SessionLocal', 'backend.api.routes.auth.SessionLocal'):
            patcher = patch(name, self.sessions)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.multiple(settings, media_local_dir=str(self.media), token_encryption_key=Fernet.generate_key().decode(), proxy_shared_secret=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(create_app())
        self.addCleanup(self.client.close)
        self.headers = {'Authorization': 'Bearer fixture-token-1'}

    def test_private_previews_require_session_and_owner(self):
        url = '/media-files/agent_1/quote_image/1.png'
        self.assertEqual(self.client.get(url).status_code, 401)
        response = self.client.get(url, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.content, b'fixture image bytes')
        self.assertIn('no-store', response.headers['cache-control'])
        self.assertEqual(self.client.get('/media-files/screenshots/agent_2/2.png', headers=self.headers).status_code, 404)

    def test_page_reconnect_keeps_existing_agent_and_encrypts_replacement(self):
        from backend.security.crypto import decrypt_token
        payload = {'user_id': 1, 'page_id': '1', 'page_name': 'Reconnected fixture', 'access_token': 'fixture-replacement-token'}
        result = self.client.post('/pages/connect', json=payload, headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['id'], 1)
        self.assertNotIn('access_token', result.json())
        with self.sessions() as db:
            self.assertEqual(db.get(Agent, 1).page_id, 1)
            self.assertEqual(decrypt_token(db.get(Page, 1).access_token), payload['access_token'])
        self.assertEqual(self.client.post('/pages/connect', json={**payload, 'user_id': 2}, headers=self.headers).status_code, 403)
        self.assertEqual(self.client.post('/facebook/probe/groups', json={}, headers=self.headers).status_code, 410)

    def test_draft_retry_and_concurrent_edit_are_deterministic(self):
        draft = {'agent_id': 1, 'page_id': 1, 'content': 'New draft', 'idempotency_key': 'draft-fixture-key'}
        first = self.client.post('/posts', json=draft, headers=self.headers)
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post('/posts', json=draft, headers=self.headers)
        self.assertEqual(first.json()['id'], second.json()['id'])
        self.assertEqual(self.client.post('/posts', json={**draft, 'content': 'Different'}, headers=self.headers).status_code, 409)
        url = f"/posts/{first.json()['id']}"
        self.assertEqual(self.client.patch(url, json={'content': 'Updated', 'expected_revision': 1}, headers=self.headers).json()['revision'], 2)
        self.assertEqual(self.client.patch(url, json={'content': 'Older edit', 'expected_revision': 1}, headers=self.headers).status_code, 409)

    def test_interrupted_reply_needs_owner_reconciliation(self):
        with self.sessions() as db:
            self.assertEqual(recover_interrupted_replies(db, user_id=1), 1)
            self.assertEqual(db.get(Comment, 2).reply_status, 'replying')
            self.assertEqual(db.query(ReplyAttempt).filter_by(comment_id=1).one().status, 'uncertain')
        payload = {'outcome': 'not_replied', 'checked_on_facebook': True}
        self.assertEqual(self.client.post('/comments/2/reconcile', json=payload, headers=self.headers).status_code, 404)
        response = self.client.post('/comments/1/reconcile', json=payload, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['reply_status'], 'review')

    def test_criticism_even_when_phrased_as_question_requires_review(self):
        from backend.engagement.comment_intelligence.pipeline import classify_pending_comments
        with self.sessions() as db:
            comment = db.get(Comment, 1)
            comment.content = 'Why is this information so misleading?'
            comment.reply_status = 'pending'
            db.commit()
            self.assertEqual(classify_pending_comments(db=db, post_id=1), (1, 0))
            self.assertEqual(comment.sentiment, 'criticism')
            self.assertEqual(comment.reply_status, 'review')

    def test_authenticator_confirmation_and_one_use_recovery_code(self):
        setup = self.client.post('/account/totp/setup', json={'password': self.password}, headers=self.headers)
        self.assertEqual(setup.status_code, 200, setup.text)
        code = code_at(setup.json()['secret'], int(time.time()) // 30)
        confirm = self.client.post('/account/totp/confirm', json={'password': self.password, 'code': code}, headers=self.headers)
        self.assertEqual(confirm.status_code, 200, confirm.text)
        recovery = confirm.json()['recovery_codes'][0]
        login = {'email': 'owner1@example.test', 'password': self.password}
        self.assertEqual(self.client.post('/auth/login', json={**login, 'code': code}).status_code, 401)
        self.assertEqual(self.client.post('/auth/login', json={**login, 'code': recovery}).status_code, 200)
        self.assertEqual(self.client.post('/auth/login', json={**login, 'code': recovery}).status_code, 401)

    def test_password_change_rotates_only_the_owners_sessions(self):
        updated = self.client.post('/account/password', json={'password': self.password, 'new_password': 'fixture-replacement-password'}, headers=self.headers)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(self.client.get('/auth/me').status_code, 200)
        self.assertEqual(self.client.get('/auth/me', headers=self.headers).status_code, 401)
        unrelated = self.client.get('/auth/me', headers={'Authorization': 'Bearer fixture-token-2'})
        self.assertEqual(unrelated.json()['id'], 2)

    def test_daily_allowance_and_concurrency_are_per_account(self):
        reserve_generation(1, 'text')
        with self.assertRaises(HTTPException) as exhausted:
            reserve_generation(1, 'text')
        self.assertEqual(exhausted.exception.status_code, 429)
        reserve_generation(2, 'text')
        with patch.object(settings, 'generation_concurrency', 1), generation_slot(1):
            with generation_slot(2):
                with self.assertRaises(HTTPException) as busy, generation_slot(1):
                    self.fail('An extra generation slot was granted')
                self.assertEqual(busy.exception.status_code, 429)

    def test_private_gateway_accepts_verified_requests(self):
        with patch.object(settings, 'proxy_shared_secret', 'fixture-gateway-key' * 2):
            self.assertEqual(self.client.get('/account', headers=self.headers).status_code, 403)
            stamp = str(int(time.time()))
            identity = 'fixture-client'
            signature = hmac.new(settings.proxy_shared_secret.encode(), '\n'.join((stamp, 'GET', '/account', identity)).encode(), hashlib.sha256).hexdigest()
            verified = {**self.headers, 'x-agentic-timestamp': stamp, 'x-agentic-client': identity, 'x-agentic-signature': signature}
            self.assertEqual(self.client.get('/account', headers=verified).status_code, 200)

    def test_operations_insights_use_latest_owned_post_snapshots(self):
        now = datetime.now(timezone.utc)
        with self.sessions() as db:
            for index in range(3):
                post = Post(agent_id=1, page_id=1, content='A measured post', post_status='published', published_time=now, content_type='text_post')
                db.add(post)
                db.flush()
                db.add(Analytics(post_id=post.id, impressions=400, engagement_rate=0.9, timestamp=now - timedelta(hours=1)))
                db.add(Analytics(post_id=post.id, impressions=500, engagement_rate=0.1, timestamp=now))
            db.get(Post, 2).post_status = 'failed'
            db.get(Post, 1).post_status = 'failed'
            db.commit()
        result = self.client.get('/operations/recommendations', headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        rows = result.json()['items']
        self.assertEqual(rows[0]['sample_size'], 3)
        self.assertAlmostEqual(rows[0]['avg_engagement_rate'], 0.1)
        alerts = self.client.get('/operations/alerts', headers=self.headers)
        self.assertEqual(alerts.status_code, 200, alerts.text)
        items = alerts.json()['items']
        self.assertEqual([row['id'] for row in items], ['post:1:failed:1'])
        self.assertEqual(self.client.post('/operations/alerts/post:1:failed:1/acknowledge', headers=self.headers).status_code, 200)
        self.assertTrue(self.client.get('/operations/alerts', headers=self.headers).json()['items'][0]['acknowledged'])


class ScheduledAutomationTests(unittest.TestCase):
    def test_recurrences_skip_gap_and_use_first_fold(self):
        cfg = ScheduleConfig(type='custom', timezone='America/New_York', times=['02:30'])
        spring = datetime(2026, 3, 8, 5, tzinfo=timezone.utc)
        self.assertEqual(compute_next_slots(cfg, now_utc=spring, horizon_hours=12), [])
        fall = datetime(2026, 11, 1, 4, tzinfo=timezone.utc)
        cfg = ScheduleConfig(type='custom', timezone='America/New_York', times=['01:30'])
        self.assertEqual(compute_next_slots(cfg, now_utc=fall, horizon_hours=12), [datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)])
