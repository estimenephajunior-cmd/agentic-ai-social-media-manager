# Backend (FastAPI + Celery)

The API, background workers, and Next.js dashboard share PostgreSQL, Redis, and media storage.

## Configure and start with Docker

1. Copy `.env.example` to `.env` and configure your AI provider keys. Generate a persistent token encryption key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and set `TOKEN_ENCRYPTION_KEY`. Keep this key across restarts and back it up securely.
2. Set `POSTGRES_PASSWORD` for a new deployment. If the password contains URI-reserved characters, configure an encoded database connection URL in Compose. Updating this setting does not change the password inside an existing PostgreSQL volume.
3. Run `docker compose up --build -d`. Compose first waits for PostgreSQL and Redis, then runs the one-shot `migrate` service. The API and workers start only after migrations succeed. API/worker images receive `.env` at runtime; credentials are excluded from build context.
4. Create the owner account: `docker compose exec backend python -m backend.security.manage_user --email owner@example.com`. Enter a strong password at the prompt. There is no default demo password.
5. Open the dashboard at `http://localhost:3000`. For a local HTTP-only setup, explicitly configure `AUTH_COOKIE_SECURE=false`; public deployments must use HTTPS and secure cookies.

The frontend talks to `http://backend:8000` on the internal Docker network through its same-origin proxy. Media previews default to `/api/backend` too, so remote browsers never need a container hostname or localhost API address. Set `NEXT_PUBLIC_API_BASE_URL` before building only to use a separate browser-reachable media origin. Browser CORS origins must match the configured dashboard origin.

PostgreSQL and Redis host ports bind to loopback. The API and dashboard ports are public to the host; place them behind HTTPS and appropriate network controls for deployment. Local media is kept in the shared `media_data` volume used by the API and every worker. Redis uses AOF persistence. Never remove production volumes as a routine upgrade step.

Check `docker compose ps`, `docker compose logs migrate`, and `docker compose logs backend worker_scheduler` when diagnosing startup. `/health` is a minimal public readiness probe: it returns HTTP 503 when the database or broker is unavailable and never exposes connection URLs. Task heartbeats are shared in Redis and available through the authenticated orchestrator status endpoint.

## Migrations and upgrades

`python -m backend.db.migrate` creates all registered tables for a fresh SQLite or PostgreSQL database and applies additive upgrades to existing tables. PostgreSQL upgrades run under a transaction-scoped advisory lock. The Compose migration service performs this once before workers start; `AUTO_MIGRATE=false` inside containers prevents every API process from racing to migrate.

Back up the database and media before upgrading. Stop application services, run the migration service, then start the new API/workers together. Migration errors must be resolved before services start; incompatible existing duplicate platform IDs or generation keys deliberately fail their unique index migration instead of silently discarding data. The old `python -m backend.db.init_db` entry point delegates to the same migrations.

Tokens from older plaintext installations require `python -m backend.security.migrate_tokens --encrypt-legacy` before autonomous tasks are resumed. Configure `TOKEN_ENCRYPTION_KEY` first. For key rotation, set the old key in the temporary process variable `PREVIOUS_TOKEN_ENCRYPTION_KEY` and the new target in `TOKEN_ENCRYPTION_KEY`, then run the same command. The migration is transactional and refuses undecryptable ciphertext. Keep the existing encryption key when upgrading without rotation; never replace it just to restart the app.

When upgrading an existing installation, provision a password for the **existing owner's email** to retain its account ID and access to its Pages and Agents. Creating a new email creates a separate account with no access to the original account's data.

## Local development without Docker

Install `backend/requirements.txt` into a virtual environment. Python 3.12 is used by Docker. Set `DATABASE_URL=sqlite:///./agentic_dev.db`, `CELERY_ALWAYS_EAGER=true`, and `DEV_BACKGROUND_TICKS=true` only for local development. Run `python -m backend.db.migrate`, create your account with the owner CLI, and start `uvicorn backend.api.main:app --reload` plus the Next.js dev server. The supplied PowerShell scripts load `.env.nodocker`; do not use eager/background development settings in production.

For production-like local processes, start PostgreSQL and Redis, configure their URLs, run migrations, and start Celery workers and one Beat process. The screenshot feature also needs `python -m playwright install chromium`; Docker installs Chromium and its Linux dependencies during image build.

## Background schedules

Only one Celery Beat process should run for a deployment.

- With `ORCHESTRATOR_ENABLED=true`, Beat fans out `orchestrator.tick` every two minutes. This refreshes RSS sources, schedules content, and runs per-agent work and analytics.
- With `ORCHESTRATOR_ENABLED=false`, Beat schedules RSS/content every five minutes, comment monitoring every two minutes, engagement every five minutes, analytics every fifteen minutes, and agent cycles every six hours.
- In both modes, a dedicated publishing tick runs every minute so generation cannot hold up due posts. The two scheduling modes are mutually exclusive to avoid duplicate background loops.

Generation slots and topic claims have thirty-minute leases. Interrupted generation is recovered only within the requesting agent/user scope; expired workers cannot overwrite replacement reservations. Publishing outcomes with an ambiguous network response are marked `uncertain` and must be reconciled against Facebook before a manual retry, because Facebook has no general publication idempotency key.

Queue routing is defined in `backend/workers/celery_app.py`; Compose runs dedicated content, scheduler, comments, analytics, agent, and engagement workers plus a default worker for coordination. Adjust `WORKER_CONCURRENCY` to match available memory and provider quotas.

## Facebook and media

Connected Page access tokens are encrypted. Content review and approval happen in Content Studio and Scheduler. Local images can be uploaded as bytes through Graph API, so local development does not require exposing its media URLs publicly. Cross-container local uploads work through the shared media volume. S3-compatible storage is available with `MEDIA_STORAGE=s3` and the `S3_*` settings; its public/CDN object URLs must be reachable by Facebook.

The comment pipeline classifies, suggests, and sends replies according to each agent's settings. Manual reply approval and ignored status are respected. Internal comment pinning is a dashboard highlight, not a promise to pin a comment on Facebook.

Posts interrupted during a send become `uncertain`. Check the Page in Facebook before manually reconciling them; they are never automatically resent because a lost response can still mean Facebook accepted the post. Generation/topic leases recover after 30 minutes; old workers cannot overwrite replacement reservations. Pause workers before token migration or account maintenance.

After checking Facebook, call authenticated `POST /posts/{id}/reconcile` with `checked_on_facebook: true` and either `outcome: "published"` plus `platform_post_id` (optionally the actual `published_time`), or `outcome: "not_published"`. A confirmed unsent post becomes an unapproved draft; nothing is sent by reconciliation. It must be approved and queued separately to try again. Only uncertain sends may use this endpoint.

Outbound media and RSS downloads accept public HTTP/HTTPS destinations on standard ports only. Redirects are revalidated and DNS is pinned. Screenshot capture disables page JavaScript and intercepts all browser resources, so sites requiring client-side rendering may produce incomplete previews. Video/Stability provider-job endpoints require an administrator until per-user provider job ownership is implemented.

Analytics collects Page followers, impressions, likes, comments, shares, and engagement. Sampling errors are logged rather than written as successful zero-valued snapshots. API routes require an authenticated account and scope data to that account.

## Verification

Run the mocked regression suite with `python -m unittest discover -s backend/tests`. It uses temporary databases and fake provider clients. Frontend checks are `npm run lint` and `npx tsc --noEmit` in `frontend/web`.

After building the frontend, `python -m backend.tests.browser_smoke` verifies protected navigation, browser sign-in, SSR session forwarding, tenant isolation, and sign-out using temporary SQLite fixtures. It starts isolated services on ports 8011 and 3011 with automation disabled and shuts them down afterward. Install Playwright Chromium or use the local Windows Edge installation; no Facebook/provider calls are made.

The scripts in `scripts/smoke_test_full_flow.py` and `backend/scripts/e2e_facebook_smoke_test.py` publish real content. They are manual integration tools for a dedicated test Page and are not part of the automated regression suite.
