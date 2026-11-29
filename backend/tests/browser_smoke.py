"""Production browser acceptance with disposable accounts and a mock provider.

Build frontend/web first, then run with the project venv:
python -m backend.tests.browser_smoke
Add --lighthouse for the optional authenticated mobile performance baseline.
Requires local Edge (or Playwright Chromium) and uses its own temporary database.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import requests


def unused_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def configure_fixture() -> None:
    """Install a deterministic model only in the short-lived API process."""
    from backend.content_engine import engine
    from backend.content_engine.models import ContentResponse

    def generate(_self, *, agent, req):
        output = {"reply": "A deterministic reply suggestion."} if req.content_type == "comment_reply" else {
            "body": f"Fixture generation for {req.spec.topic}", "hook": "Fixture introduction",
            "insight": "Fixture idea", "call_to_action": "Fixture closing", "hashtags": [],
        }
        return ContentResponse(agent_id=agent.id, platform=req.platform, content_type=req.content_type,
                               topic=req.spec.topic, provider="fixture", output=output)

    engine._build_provider = lambda: None
    engine.ContentGenerationEngine._generate = generate


def lighthouse(base: str, directory: Path, edge: Path, cookies: requests.cookies.RequestsCookieJar) -> None:
    cli = os.environ.get("AGENTIC_TEST_LIGHTHOUSE_CLI")
    if cli:
        command = [shutil.which("node"), str(Path(cli).resolve(strict=True))]
    else:
        npx = shutil.which("npx.cmd" if os.name == "nt" else "npx")
        if npx is None:
            raise RuntimeError("Node.js npx is required for the Lighthouse baseline")
        command = [npx, "--yes", "lighthouse@13.6.0"]
    env = os.environ.copy()
    chrome = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
    if chrome.exists():
        env["CHROME_PATH"] = str(chrome)
    elif edge.exists():
        env["CHROME_PATH"] = str(edge)
    env["LH_SENTRY_ENABLED"] = "false"
    header_file = directory / "lighthouse-headers.json"
    header_file.write_text(json.dumps({"Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items())}), encoding="utf-8")
    metrics = ("first-contentful-paint", "largest-contentful-paint", "total-blocking-time",
               "cumulative-layout-shift", "speed-index", "total-byte-weight", "server-response-time")
    for path in ("dashboard", "studio", "comments"):
        url = f"{base}/{path}"
        report_file = directory / f"lighthouse-{path}.json"
        subprocess.run([*command, url, "--quiet", "--chrome-flags=--headless", "--no-enable-error-reporting",
                        "--only-categories=performance,accessibility", "--output=json",
                        f"--output-path={report_file}", f"--extra-headers={header_file}"],
                       env=env, check=True, timeout=120)
        report = json.loads(report_file.read_text(encoding="utf-8"))
        assert report["finalDisplayedUrl"] == url, f"Lighthouse did not stay on authenticated /{path}"
        summary = {"route": f"/{path}", "version": report["lighthouseVersion"],
                   "browser": report["environment"]["hostUserAgent"],
                   "settings": {k: report["configSettings"][k] for k in ("formFactor", "throttlingMethod", "throttling")},
                   "scores": {k: v["score"] for k, v in report["categories"].items()},
                   "audits": {name: round(report["audits"][name]["numericValue"], 3) for name in metrics},
                   "failed_accessibility_audits": {item["id"]: [node.get("node", {}).get("selector")
                       for node in report["audits"][item["id"]].get("details", {}).get("items", [])[:6]]
                       for item in report["categories"]["accessibility"]["auditRefs"]
                       if report["audits"][item["id"]].get("score") == 0},
                   "resources": {resource["resourceType"]: [resource["requestCount"], resource["transferSize"]]
                                 for resource in report["audits"].get("resource-summary", {}).get("details", {}).get("items", [])}}
        print("LIGHTHOUSE " + json.dumps(summary), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lighthouse", action="store_true", help="Also run the authenticated Lighthouse mobile baseline")
    parser.add_argument("--lighthouse-only", action="store_true", help="Run only the authenticated Lighthouse mobile baseline")
    parser.add_argument("--web-dir", type=Path, default=os.environ.get("MAR_WEB_DIR"),
                        help="Start a production build from a staged frontend directory")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    web_dir = args.web_dir.resolve() if args.web_dir else root / "frontend/web"
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js is required to start the production build")
    if not (web_dir / ".next-build/BUILD_ID").is_file():
        raise RuntimeError(f"Run npm run build in {web_dir} before running browser acceptance")
    processes = []
    with tempfile.TemporaryDirectory(prefix="agentic-browser-test-", ignore_cleanup_errors=True) as directory:
        directory = Path(directory)
        api_port, web_port = unused_port(), unused_port()
        while api_port == web_port:
            web_port = unused_port()
        api_base, web_base = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
        fixture_secret = secrets.token_hex(32)
        env = os.environ.copy()
        env.update(ENV_FILE=str(Path(directory) / "no.env"), DATABASE_URL="sqlite:///" + str(Path(directory) / "test.db"),
                   CELERY_ALWAYS_EAGER="true", AUTO_MIGRATE="false", DEV_BACKGROUND_TICKS="false",
                   AUTH_COOKIE_SECURE="false", ENVIRONMENT="test", MEDIA_LOCAL_DIR=str(Path(directory) / "media"),
                   CORS_ALLOW_ORIGINS=web_base, API_BASE_URL=api_base, PROXY_SHARED_SECRET=fixture_secret,
                   NEXT_PUBLIC_API_BASE_URL="/api/backend", NODE_ENV="production", MEDIA_STORAGE="local",
                   RATE_LIMIT_PER_MINUTE="1000", OPENAI_API_KEY="", GEMINI_API_KEY="", ANTHROPIC_API_KEY="",
                   STABILITY_API_KEY="", STABLE_DIFFUSION_API_URL="")
        # This child only creates temporary fixtures. No real page credentials exist.
        setup = """
from backend.db.migrate import run_migrations
from backend.db.session import SessionLocal
from backend.models.user import User
from backend.models.page import Page
from backend.models.agent import Agent
from backend.models.analytics import Analytics
from backend.models.auth_session import AuthSession
from backend.models.comment import Comment
from backend.models.post import Post
from backend.security.auth import hash_password, token_digest
from config.settings import settings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from PIL import Image
run_migrations()
now = datetime.now(timezone.utc)
with SessionLocal() as db:
    for n in (1,2):
        user = User(id=n,email=f'owner{n}@test.invalid',password=hash_password('temporary-test-password'))
        db.add(user);db.flush()
        page=Page(id=n,user_id=n,platform='facebook',page_id=f'fake-{n}',access_token='not-a-real-token',page_name=f'Fixture Page {n}')
        db.add(page);db.flush()
        db.add(Agent(id=n,user_id=n,page_id=page.id,name=f'Private Agent {n}',status='paused'))
    db.add(AuthSession(user_id=2,token_hash=token_digest('expired-fixture-token'),expires_at=now-timedelta(hours=1)))
    urls = ['/media-files/agent_2/carousel_slide/one.png', '/media-files/agent_2/carousel_slide/two.png']
    for url, color in zip(urls, ('navy', 'seagreen')):
        path = Path(settings.media_local_dir) / url.removeprefix('/media-files/')
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB',(120,90),color).save(path)
    db.add_all([
        Post(id=19,agent_id=1,page_id=1,content='Other account published fixture',post_status='published',approved=True,published_time=now),
        Post(id=20,agent_id=2,page_id=2,content='Unpublished carousel fixture',content_type='carousel_post',media_urls=urls,post_status='draft'),
        Post(id=21,agent_id=2,page_id=2,content='Scheduled review fixture',post_status='scheduled',scheduled_time=now+timedelta(days=2)),
        Post(id=22,agent_id=2,page_id=2,content='Uncertain delivery fixture',post_status='uncertain',error_message='Fixture result unknown',publish_started_at=now),
        Post(id=23,agent_id=2,page_id=2,content='Public content fixture',post_status='published',approved=True,published_time=now,platform_post_id='fixture-23'),
        Post(id=24,agent_id=2,page_id=2,content='Failed delivery fixture',post_status='failed',error_message='Fixture: delivery failed',publish_started_at=now),
        Post(id=27,agent_id=2,page_id=2,content='Second observed post',post_status='published',approved=True,published_time=now-timedelta(days=1),platform_post_id='fixture-27'),
        Post(id=28,agent_id=2,page_id=2,content='Third observed post',post_status='published',approved=True,published_time=now-timedelta(days=2),platform_post_id='fixture-28'),
    ]); db.flush()
    db.add_all([
        Comment(id=25,post_id=23,comment_id='fixture-comment-25',author='Fixture Reader',content='Fixture question about the first post.',sentiment='question',reply_status='pending'),
        Comment(id=26,post_id=23,comment_id='fixture-comment-26',author='Fixture Reviewer',content='Fixture uncertain reply needing attention.',sentiment='criticism',reply_status='uncertain',reply_started_at=now,reply_error='Fixture: worker interrupted'),
        Analytics(post_id=19,impressions=100,likes=3,engagement_rate=3,timestamp=now),
        Analytics(post_id=23,impressions=100,likes=4,engagement_rate=4,timestamp=now),
        Analytics(post_id=27,impressions=100,likes=5,engagement_rate=5,timestamp=now),
        Analytics(post_id=28,impressions=100,likes=6,engagement_rate=6,timestamp=now),
    ])
    db.commit()
"""
        subprocess.run([sys.executable, "-c", setup], cwd=root, env=env, check=True)
        api_log = open(Path(directory) / "api.log", "w+")
        web_log = open(Path(directory) / "web.log", "w+")
        try:
            api_launcher = f"from backend.tests.browser_smoke import configure_fixture; configure_fixture(); import uvicorn; uvicorn.run('backend.api.main:app', host='127.0.0.1', port={api_port}, proxy_headers=False)"
            processes.append(subprocess.Popen([sys.executable, "-c", api_launcher],
                                               cwd=root, env=env, stdout=api_log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
            processes.append(subprocess.Popen([node, "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", str(web_port)],
                                               cwd=web_dir, env=env, stdout=web_log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
            for url in (api_base + "/health", web_base + "/login"):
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
            proxy_check = requests.post(web_base + "/api/backend/auth/login",
                json={"email": "owner2@test.invalid", "password": "temporary-test-password"},
                headers={"Origin": web_base}, timeout=15)
            if proxy_check.status_code != 200:
                raise RuntimeError(f"Proxy sign-in boundary failed: HTTP {proxy_check.status_code}: {proxy_check.text[:300]}")
            blocked = requests.post(web_base + "/api/backend/auth/login", json={},
                                    headers={"Origin": "https://attacker.invalid"}, timeout=15)
            assert blocked.status_code == 403, "Cross-origin login must be rejected"
            assert requests.get(api_base + "/auth/me", timeout=5).status_code == 403, "Unsigned gateway request was accepted"
            edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
            if args.lighthouse_only:
                lighthouse(web_base, directory, edge, proxy_check.cookies)
                return
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True, **({"executable_path": str(edge)} if edge.exists() else {}))
                try:
                    page = browser.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.goto(web_base + "/agents")
                    page.wait_for_url("**/login")
                    page.get_by_label("Email").fill("owner2@test.invalid")
                    page.get_by_label("Password", exact=True).fill("temporary-test-password")
                    with page.expect_response("**/api/backend/auth/login", timeout=30000) as login_result:
                        page.get_by_role("button", name="Sign in", exact=True).click()
                    if login_result.value.status != 200:
                        raise RuntimeError(f"Browser sign-in failed: HTTP {login_result.value.status}: {login_result.value.text()[:300]}")
                    page.wait_for_url("**/dashboard", timeout=30000)
                    agents_page = page.goto(web_base + "/agents")
                    assert agents_page and "frame-ancestors 'none'" in agents_page.headers.get("content-security-policy", "")
                    assert agents_page.headers.get("x-content-type-options") == "nosniff"
                    page.get_by_text("Private Agent 2", exact=True).first.wait_for()
                    assert page.get_by_text("Private Agent 1", exact=True).count() == 0
                    # Test proxy+API isolation even with forged legacy demo user ID.
                    result = page.request.get(web_base + "/api/backend/agents?user_id=1")
                    assert result.ok and result.json() == [], "Forged tenant ID exposed records"
                    media = web_base + "/api/backend/media-files/agent_2/carousel_slide/one.png"
                    assert requests.get(media, timeout=5).status_code == 401
                    other = requests.post(web_base + "/api/backend/auth/login", timeout=15,
                                          json={"email": "owner1@test.invalid", "password": "temporary-test-password"})
                    assert other.ok and requests.get(media, cookies=other.cookies, timeout=5).status_code == 404
                    owned = page.request.get(media)
                    assert owned.ok and owned.headers["content-type"] == "image/png" and "no-store" in owned.headers["cache-control"]
                    assert page.request.get(web_base + "/api/backend/account").ok
                    expired = browser.new_context()
                    try:
                        expired.add_cookies([{"name": "agentic_session", "value": "expired-fixture-token", "url": web_base}])
                        expired_page = expired.new_page()
                        expired_page.goto(web_base + "/dashboard")
                        expired_page.wait_for_url("**/login")
                        assert expired.request.get(web_base + "/api/backend/auth/me").status == 401
                    finally:
                        expired.close()
                    from backend.tests.browser_journey import interaction_probe, responsive, workflow
                    state = page.context.storage_state()
                    responsive(browser, web_base, state)
                    workflow(browser, web_base, state)
                    if args.lighthouse:
                        interaction_probe(browser, web_base, state)
                    page.get_by_role("button", name="Sign out", exact=True).click()
                    page.wait_for_url("**/login")
                    assert page.request.get(web_base + "/api/backend/auth/me").status == 401
                    relevant_errors = [e for e in errors if "401" not in e and "Failed to load resource" not in e]
                    assert not relevant_errors, f"Browser errors: {relevant_errors}"
                    print("PASS: signed gateway, protected redirects, browser login, server cookie forwarding, tenant isolation, media and account privacy, expiry, logout and revocation", flush=True)
                finally:
                    browser.close()
            if args.lighthouse:
                lighthouse(web_base, directory, edge, proxy_check.cookies)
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
