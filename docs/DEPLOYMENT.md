# Private Facebook manager deployment

The production compose stack requires `POSTGRES_PASSWORD`, `TOKEN_ENCRYPTION_KEY`
(a Fernet key), and a random `PROXY_SHARED_SECRET`. The same proxy secret is passed
only to the Next.js server and backend. Never prefix it with `NEXT_PUBLIC_`.
Use a URL-safe database password or percent-encode it in an explicit connection URL.
There are no production fallback credentials. Keep account provisioning closed;
use `python -m backend.security.manage_user --help` inside the backend container.

Terminate HTTPS at a reverse proxy in front of the frontend and redirect HTTP to
HTTPS. Enable HSTS at that boundary only after HTTPS works for the whole host.
Secure session cookies are mandatory in the production compose configuration.
The backend port binds to loopback for local administration; do not expose it to
the internet. The frontend uses the Docker network for backend access. PostgreSQL
and Redis ports bind to loopback. Restrict host access with the OS firewall.
Do not trust arbitrary client `X-Forwarded-For` headers. Uvicorn starts with
`--no-proxy-headers`; the Next server signs gateway identities with a fresh HMAC
that binds the HTTP method and path. Backend requests must carry that signature
when `PROXY_SHARED_SECRET` is configured. Set the frontend's optional
`TRUSTED_CLIENT_IP_HEADER` only when the HTTPS gateway overwrites that header and
direct access to Next.js is blocked. Otherwise leave it unset and use account
rate limiting. Never set it to an unverified client-controlled header.

Backend, workers and frontend run without root. Backend containers drop Linux
capabilities and prohibit privilege escalation. Keep the media and beat volumes
writable by UID 10001. The Node runtime uses the image's `node` user. The PostgreSQL
and Redis images manage their own service users; do not override their startup
users without testing volume permissions.

The migration service must complete before API and workers start. It is the sole
production schema runner; API `AUTO_MIGRATE` is disabled. Back up first, run new
migrations on a restored copy, and verify application compatibility before a
production upgrade. Restart workers after deploying changed task code. Inspect
queued/uncertain deliveries before recovery; a timed-out external write must not
be blindly resent.

## Repeatable fixture verification

Run `python scripts/verify-release.py` with Docker available. This creates a unique
`mar-release-<random>` compose project, supplies an empty env file, and exposes no
host ports. It builds a non-root backend, applies migrations twice to disposable
PostgreSQL, checks tenant isolation, API authentication/readiness and Redis worker
transport, then restores a `pg_dump` archive into a second database and restores
the media tar archive into another volume. It verifies both restored contents and
reruns migrations. Cleanup targets only that generated fixture project.

No Facebook or AI calls occur in these checks. Real publishing, permissions,
provider billing, S3 policy and live Page reconciliation require separate opt-in
acceptance on a dedicated test Page. These fixture checks do not prove provider
availability or production load capacity.

## Backup and recovery

For production, schedule encrypted PostgreSQL `pg_dump --format=custom` backups
and a consistent backup of the media volume (or enable private S3 versioning and
retention). Record the application version and schema revision with each backup.
Keep backups outside the Docker host. Back up encryption keys separately with
restricted access: page tokens and TOTP secrets cannot be recovered without them.
Never commit keys, database dumps or session data to the repository.

Restore into a new isolated database and volume first. Run `pg_restore
--exit-on-error --no-owner`, restore media, apply the matching application's
migrations, and confirm ownership checks, previews, account access and record
counts. Keep automation disabled throughout restoration. Reconcile in-flight
external actions before enabling workers. Only switch production after the
restored instance is verified. The fixture script exercises the mechanics;
operators must also prove restoration of an actual encrypted backup before launch.

CI runs backend regressions, frontend lint/type/build checks, Python/npm
vulnerability scans, redacted secret scanning, and the disposable stack test.
Resolve scan failures before release; do not treat a passing build as a security
certification. Dependency range resolution currently needs a Python lockfile for
fully reproducible provider dependency builds.
