"""Disposable PostgreSQL/Redis acceptance checks; never loads project credentials."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import time


def main() -> None:
    if os.environ.get('RELEASE_FIXTURE') != '1' or os.environ.get('ENVIRONMENT') != 'test':
        raise SystemExit('Only run through docker-compose.verify.yml')
    from sqlalchemy import make_url, text
    from backend.db.session import SessionLocal, engine
    from backend.db.migrate import run_migrations
    from backend.models.user import User
    from backend.models.page import Page
    from backend.models.agent import Agent
    from backend.models.post import Post
    from backend.models.media_asset import MediaAsset
    from backend.workers.celery_app import celery_app
    from backend.security.tenant import scope_session
    from backend.security.auth import hash_password
    from config.settings import settings

    url = make_url(settings.database_url)
    if url.host != 'postgres' or url.database not in {'agentic_fixture', 'agentic_restore'}:
        raise SystemExit('Refusing a non-fixture database')
    assert os.getuid() != 0, 'Backend container must run without root'
    proof = Path(settings.media_local_dir) / 'restore-proof.txt'
    png_header = b'\x89PNG\r\n\x1a\n'
    if '--restored' in sys.argv:
        with SessionLocal() as db:
            assert db.query(Post).filter(Post.content == 'Fixture restore proof').count() == 1
            asset = db.query(MediaAsset).filter_by(kind='quote_image').one()
            assert asset.storage_url.startswith('/media-files/')
            image = Path(settings.media_local_dir) / asset.storage_url.removeprefix('/media-files/')
            assert image.read_bytes().startswith(png_header)
        assert proof.read_text() == 'fixture-media-restore-proof\n'
        run_migrations()
        print('PASS: PostgreSQL dump restored, media archive restored, migrations repeat after restore, non-root runtime')
        return

    run_migrations()
    run_migrations()
    password = 'fixture-disposable-password'
    with SessionLocal() as db:
        first = User(email='fixture-one@example.invalid', password=hash_password(password))
        second = User(email='fixture-two@example.invalid', password=hash_password(password))
        db.add_all([first, second]); db.flush()
        page = Page(user_id=first.id, platform='facebook', page_id='fixture', access_token='fixture-never-used')
        db.add(page); db.flush()
        agent = Agent(user_id=first.id, page_id=page.id, name='Fixture paused agent', status='paused')
        db.add(agent); db.flush()
        db.add(Post(agent_id=agent.id, page_id=page.id, content='Fixture restore proof', post_status='draft'))
        agent_id = agent.id
        db.commit()
        other_id = second.id
    with SessionLocal() as db:
        scope_session(db, other_id)
        assert db.query(Post).count() == 0, 'PostgreSQL tenant scope leaked fixture data'
        assert db.query(Post).update({Post.content: 'should not change'}) == 0
        db.rollback()
    proof.write_text('fixture-media-restore-proof\n')
    # Real Redis transport + real worker remote-control request/reply. This does
    # not enqueue publishing, generation, or any task capable of a provider call.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if celery_app.control.inspect(timeout=2).ping():
            break
    else:
        raise AssertionError('Fixture Celery worker did not answer through Redis')
    import requests
    base = 'http://api:8000'
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            response = requests.get(f'{base}/health', timeout=5)
            if response.ok:
                break
        except requests.RequestException:
            pass
        time.sleep(0.5)
    else:
        raise AssertionError('Disposable API never became ready')
    assert response.json()['broker_ok'] and response.json()['db_ok']
    response = requests.get(f'{base}/posts', timeout=5)
    assert response.status_code == 401, response.text
    with requests.Session() as owner, requests.Session() as other:
        for client, email in ((owner, 'fixture-one@example.invalid'), (other, 'fixture-two@example.invalid')):
            response = client.post(f'{base}/auth/login', json={'email': email, 'password': password}, timeout=10)
            assert response.status_code == 200, response.text
        request = {
            'kind': 'media',
            'payload': {
                'agent_id': agent_id,
                'kind': 'quote_image',
                'provider': 'render',
                'size': '512x512',
                'text': 'Fixture worker restore proof',
            },
            'idempotency_key': 'fixture-render-once',
        }
        response = owner.post(f'{base}/jobs', json=request, timeout=10)
        assert response.status_code == 202, response.text
        job_id = response.json()['id']
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            response = owner.get(f'{base}/jobs/{job_id}', timeout=5)
            assert response.status_code == 200, response.text
            job = response.json()
            if job['status'] == 'succeeded':
                break
            assert job['status'] in {'queued', 'running'}, job
            time.sleep(0.25)
        else:
            raise AssertionError('Fixture worker did not finish rendering')
        response = owner.post(f'{base}/jobs', json=request, timeout=10)
        assert response.status_code == 202 and response.json()['id'] == job_id, response.text
        assert other.get(f'{base}/jobs/{job_id}', timeout=5).status_code == 404
        image = f"{base}{job['result']['url']}"
        assert requests.get(image, timeout=5).status_code == 401
        assert other.get(image, timeout=5).status_code == 404
        response = owner.get(image, timeout=5)
        assert response.status_code == 200 and response.content.startswith(png_header)
        assert response.headers['cache-control'] == 'no-store'
        response = owner.get(f'{base}/operations/activity', timeout=5)
        assert response.status_code == 200, response.text
        assert any(item['kind'] == 'job' and item['status'] == 'succeeded' for item in response.json()['items'])
        response = other.get(f'{base}/operations/activity', timeout=5)
        assert response.status_code == 200 and not response.json()['items'], response.text
    with engine.connect() as conn:
        assert conn.execute(text('SELECT 1')).scalar() == 1
        assert conn.execute(text('SELECT COUNT(*) FROM schema_revisions')).scalar() >= 2
    print('PASS: PostgreSQL migrations, tenant isolation, Redis worker rendering, job idempotency, private media, API readiness/auth, non-root runtime')


if __name__ == '__main__':
    main()
