"""Opt-in browser smoke test using temporary data and disabled automation.

Build frontend/web first, then run with the project venv:
python -m backend.tests.browser_smoke
Requires local Edge (or Playwright Chromium); never uses the real .env/database.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import requests


def main():
    root = Path(__file__).resolve().parents[2]
    processes = []
    with tempfile.TemporaryDirectory(prefix="agentic-browser-test-", ignore_cleanup_errors=True) as directory:
        env = os.environ.copy()
        env.update(ENV_FILE=str(Path(directory) / "no.env"), DATABASE_URL="sqlite:///" + str(Path(directory) / "test.db"),
                   CELERY_ALWAYS_EAGER="true", AUTO_MIGRATE="false", DEV_BACKGROUND_TICKS="false",
                   AUTH_COOKIE_SECURE="false", ENVIRONMENT="test", MEDIA_LOCAL_DIR=str(Path(directory) / "media"),
                   CORS_ALLOW_ORIGINS="http://127.0.0.1:3011", API_BASE_URL="http://127.0.0.1:8011",
                   NEXT_PUBLIC_API_BASE_URL="/api/backend", NODE_ENV="production")
        # This child only creates temporary fixtures. No real page credentials exist.
        setup = """
from backend.db.migrate import run_migrations
from backend.db.session import SessionLocal
from backend.models.user import User
from backend.models.page import Page
from backend.models.agent import Agent
from backend.security.auth import hash_password
run_migrations()
with SessionLocal() as db:
    for n in (1,2):
        user = User(id=n,email=f'owner{n}@test.invalid',password=hash_password('temporary-test-password'))
        db.add(user);db.flush()
        page=Page(user_id=n,platform='facebook',page_id=f'fake-{n}',access_token='not-a-real-token')
        db.add(page);db.flush()
        db.add(Agent(user_id=n,page_id=page.id,name=f'Private Agent {n}',status='paused'))
    db.commit()
"""
        subprocess.run([sys.executable, "-c", setup], cwd=root, env=env, check=True)
        api_log = open(Path(directory) / "api.log", "w+")
        web_log = open(Path(directory) / "web.log", "w+")
        try:
            processes.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.api.main:app", "--host", "127.0.0.1", "--port", "8011"],
                                               cwd=root, env=env, stdout=api_log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
            processes.append(subprocess.Popen([shutil.which("node"), "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", "3011"],
                                               cwd=root / "frontend/web", env=env, stdout=web_log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
            for url in ("http://127.0.0.1:8011/health", "http://127.0.0.1:3011/login"):
                deadline = time.monotonic() + 60
                while True:
                    try:
                        if requests.get(url, timeout=3).status_code == 200:
                            break
                    except requests.RequestException:
                        pass
                    if time.monotonic() > deadline:
                        raise RuntimeError("Temporary verification service did not become ready")
                    time.sleep(.5)
            from playwright.sync_api import sync_playwright
            proxy_check = requests.post("http://127.0.0.1:3011/api/backend/auth/login",
                json={"email": "owner2@test.invalid", "password": "temporary-test-password"},
                headers={"Origin": "http://127.0.0.1:3011"}, timeout=15)
            if proxy_check.status_code != 200:
                raise RuntimeError(f"Proxy sign-in boundary failed: HTTP {proxy_check.status_code}: {proxy_check.text[:300]}")
            blocked = requests.post("http://127.0.0.1:3011/api/backend/auth/login", json={},
                                    headers={"Origin": "https://attacker.invalid"}, timeout=15)
            assert blocked.status_code == 403, "Cross-origin login must be rejected"
            with sync_playwright() as playwright:
                edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
                browser = playwright.chromium.launch(headless=True, **({"executable_path": str(edge)} if edge.exists() else {}))
                try:
                    page = browser.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.goto("http://127.0.0.1:3011/agents")
                    page.wait_for_url("**/login")
                    page.get_by_label("Email").fill("owner2@test.invalid")
                    page.get_by_label("Password").fill("temporary-test-password")
                    with page.expect_response("**/api/backend/auth/login", timeout=30000) as login_result:
                        page.get_by_role("button", name="Sign in", exact=True).click()
                    if login_result.value.status != 200:
                        raise RuntimeError(f"Browser sign-in failed: HTTP {login_result.value.status}: {login_result.value.text()[:300]}")
                    page.wait_for_url("**/dashboard", timeout=30000)
                    page.goto("http://127.0.0.1:3011/agents")
                    page.get_by_text("Private Agent 2", exact=True).first.wait_for()
                    assert page.get_by_text("Private Agent 1", exact=True).count() == 0
                    # Test proxy+API isolation even with forged legacy demo user ID.
                    result = page.request.get("http://127.0.0.1:3011/api/backend/agents?user_id=1")
                    assert result.ok and result.json() == [], "Forged tenant ID exposed records"
                    page.get_by_role("button", name="Sign out", exact=True).click()
                    page.wait_for_url("**/login")
                    assert page.request.get("http://127.0.0.1:3011/api/backend/auth/me").status == 401
                    relevant_errors = [e for e in errors if "401" not in e and "Failed to load resource" not in e]
                    assert not relevant_errors, f"Browser errors: {relevant_errors}"
                    print("PASS: protected redirect, browser login, SSR cookie forwarding, tenant isolation, logout and revocation")
                finally:
                    browser.close()
        except Exception:
            for log in (api_log, web_log):
                log.flush();log.seek(0)
                print(log.read()[-6000:])
            raise
        finally:
            for process in reversed(processes):
                if os.name == "nt":
                    # The venv interpreter is a launcher on Windows. Stop its
                    # children too, so Uvicorn cannot outlive this test.
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill();process.wait()
            api_log.close();web_log.close()


if __name__ == "__main__":
    main()
