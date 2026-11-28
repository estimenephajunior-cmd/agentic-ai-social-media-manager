"""Build an isolated fixture stack and prove PostgreSQL/media restoration.

No .env file, host ports, live API keys or existing Docker volumes are used.
Run: python scripts/verify-release.py
"""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import uuid
import shutil


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    project = 'mar-release-' + uuid.uuid4().hex[:12]
    # Compose requires an existing env-file; an empty temporary file outside the
    # workspace prevents implicit loading of the user's .env.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='mar-release-') as temp:
        empty = Path(temp) / 'empty.env'
        empty.write_text('')
        # Stage only required source files. Besides excluding secrets by design,
        # this avoids Docker Desktop traversing inaccessible OneDrive cache dirs
        # before applying .dockerignore patterns on Windows.
        staged = Path(temp) / 'source'
        staged.mkdir()
        exclude = shutil.ignore_patterns('__pycache__', '*.pyc', '.venv', '.deps', '_tmp', '.env', '.env.*', '*.db', '*.db-*')
        for directory in ('backend', 'config'):
            shutil.copytree(root / directory, staged / directory, ignore=exclude)
        (staged / 'facebook-mcp-server').mkdir()
        for source in (root / 'facebook-mcp-server').glob('*.py'):
            shutil.copy2(source, staged / 'facebook-mcp-server' / source.name)
        shutil.copy2(root / 'docker-compose.verify.yml', staged / 'docker-compose.verify.yml')
        command = ['docker', 'compose', '--env-file', str(empty), '-f', str(staged / 'docker-compose.verify.yml'), '-p', project]

        def run(args: list[str], *, data: bytes | None = None, capture=False):
            return subprocess.run(command + args, cwd=root, check=True, input=data, stdout=subprocess.PIPE if capture else None).stdout

        try:
            run(['build', 'checks'])
            run(['up', '-d', 'postgres', 'redis', 'migrate', 'api', 'worker'])
            run(['run', '--rm', '--no-deps', 'checks'])
            dump = run(['exec', '-T', 'postgres', 'pg_dump', '-U', 'fixture', '-d', 'agentic_fixture', '--format=custom'], capture=True)
            assert dump and dump.startswith(b'PGDMP')
            run(['exec', '-T', 'postgres', 'createdb', '-U', 'fixture', 'agentic_restore'])
            run(['exec', '-T', 'postgres', 'pg_restore', '-U', 'fixture', '--no-owner', '--exit-on-error', '-d', 'agentic_restore'], data=dump)
            archive = run(['run', '--rm', '--no-deps', 'checks', 'tar', '-C', '/app/media', '-cf', '-', '.'], capture=True)
            run(['run', '--rm', '-T', '--no-deps', 'restored', 'tar', '-C', '/app/media', '-xf', '-'], data=archive)
            run(['run', '--rm', '--no-deps', 'restored'])
            print('PASS: disposable release stack and database/media restore checks')
        finally:
            # Never enumerate or remove unrelated volumes. Only this generated,
            # validated compose project can be stopped and removed.
            if not re.fullmatch(r'mar-release-[0-9a-f]{12}', project):
                raise RuntimeError('Invalid fixture project name')
            run(['down', '--volumes', '--remove-orphans'])


if __name__ == '__main__':
    main()
