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
    from backend.workers.celery_app import celery_app
    from backend.security.tenant import scope_session
    from config.settings import settings

    url = make_url(settings.database_url)
    if url.host != 'postgres' or url.database not in {'agentic_fixture', 'agentic_restore'}:
        raise SystemExit('Refusing a non-fixture database')
    assert os.getuid() != 0, 'Backend container must run without root'
    proof = Path(settings.media_local_dir) / 'restore-proof.txt'
    if '--restored' in sys.argv:
        with SessionLocal() as db:
            assert db.query(Post).filter(Post.content == 'Fixture restore proof').count() == 1
        assert proof.read_text() == 'fixture-media-restore-proof\n'
        run_migrations()
        print('PASS: PostgreSQL dump restored, media archive restored, migrations repeat after restore, non-root runtime')
        return

    run_migrations()
    run_migrations()
    with SessionLocal() as db:
        first = User(email='fixture-one@example.invalid', password='fixture-unusable-password')
        second = User(email='fixture-two@example.invalid', password='fixture-unusable-password')
        db.add_all([first, second]); db.flush()
        page = Page(user_id=first.id, platform='facebook', page_id='fixture', access_token='fixture-never-used')
        db.add(page); db.flush()
        agent = Agent(user_id=first.id, page_id=page.id, name='Fixture paused agent', status='paused')
        db.add(agent); db.flush()
        db.add(Post(agent_id=agent.id, page_id=page.id, content='Fixture restore proof', post_status='draft'))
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
    response = requests.get('http://api:8000/health', timeout=5)
    assert response.status_code == 200, response.text
    assert response.json()['broker_ok'] and response.json()['db_ok']
    response = requests.get('http://api:8000/posts', timeout=5)
    assert response.status_code == 401, response.text
    with engine.connect() as conn:
        assert conn.execute(text('SELECT 1')).scalar() == 1
    print('PASS: repeatable PostgreSQL migrations, tenant isolation, Redis worker transport, API readiness/auth, non-root runtime')


if __name__ == '__main__':
    main()
