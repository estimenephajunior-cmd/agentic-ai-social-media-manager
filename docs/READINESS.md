# Facebook manager readiness

This app manages Facebook Pages from private accounts. Each account can connect Pages, create multiple agents, generate text and images, review drafts, schedule publication, moderate replies, and track performance. PostgreSQL stores account data. Redis and Celery handle scheduled and background work. A Next.js dashboard is the main interface.

**Release decision: hold live automation until the blocked checks below pass.** Ready means the local behavior has supporting fixture evidence. Blocked means a release check, credential, or provider capability still needs verification. Experimental covers optional tools with limited support. Not implemented means the feature is absent or intentionally out of scope.

| Capability | Status | Evidence and remaining action |
| --- | --- | --- |
| Sign-in, sign-out, and closed account provisioning | Ready | `test_auth.py` checks opaque sessions, expiry, origin checks, protected routes, and revocation. The owner CLI provisions accounts. |
| Account isolation | Ready | Scoped SQLAlchemy sessions filter reads and writes. Tests cover forged ownership, parent relationships, jobs, posts, comments, private previews, and exports. |
| Account settings, password change, session revocation, TOTP | Ready | `test_private_accounts.py` covers setup, one-use codes, rotated credentials, and isolation. Setup uses a key entered into an authenticator. Recovery codes appear once. |
| Gateway identity and rate limits | Ready | Signed requests and Redis-backed rate limits have fixture coverage. Configure the shared secret on both services. A real HTTPS gateway that overwrites the configured client IP header still needs a deployment check. |
| Encryption and account recovery | Ready | Fernet token tests and masked API responses cover storage. Keep the encryption key in protected backups. The rotation command updates Page tokens and authenticator records together. |
| Page connection and reconnect | Ready | The local connection path updates an existing account/Page record and preserves its agents. Tests check encrypted replacement, retained IDs, and account ownership. |
| Page discovery and permission lifecycle | Blocked | Discovery and bulk connect use the Facebook Pages API. Confirm Page tasks, app access, and token scopes against an authorized test Page. Reconnect replaces stale credentials. There is no OAuth renewal service. [Meta Page reference](https://developers.facebook.com/docs/graph-api/reference/page/) |
| Facebook Groups | Blocked | Meta retired the required Groups API. Legacy endpoints now return HTTP 410. Existing historical records can remain in the database. [Meta v19 changelog](https://developers.facebook.com/documentation/development/graph-api/changelog/version19.0) |
| Agent builder, schedule, pause, and editing | Ready | Agents start paused and are isolated by account. Schedule validation covers daily frequency, custom times, timezone, and clock changes. Existing approval settings are preserved. |
| Agent strategy adjustment | Ready | `test_publishing.py` checks that automatic changes use stored samples and run at most daily. User-facing format recommendations are separate and reviewable. |
| Recurring orchestration and worker cadence | Blocked | `test_reservations.py` runs the scheduled dispatch entry point and tests lease fencing. Complete the disposable PostgreSQL/Redis run and check steady-state worker health on the deployment. |
| Topics and RSS | Ready | RSS parsing, destination validation, topic claims, expiry, and cross-account scope have regressions. Feed content and availability depend on the publisher. |
| Text generation, fallback, and guardrails | Blocked | Mocked tests cover supported output types, timeout and authentication fallback behavior, input validation, and pre-send guards. Confirm the selected OpenAI, Anthropic, or Gemini model and account costs on a test account. |
| Local image rendering and templates | Ready | Image dimensions and generated PNG handling are bounded. The disposable worker fixture renders a local image without a paid provider. |
| OpenAI Images, Gemini Images, Imagen, Stable Diffusion, Stability | Experimental | Provider adapters are present. Only mock responses and format checks are verified here. Validate model access and supported dimensions for each enabled provider. |
| Draft, review, scheduler, and carousel preview | Ready | Scoped draft listing, save revisions, status filters, cancellation, reopening, and delivery reconciliation use local data. Browser acceptance exercises these workflows and ownership-checked images. |
| Facebook feed publishing and attached photos | Blocked | Mocked tests cover single delivery, all carousel slides, failure and uncertainty, and outbox recovery. Validate real text, photo, and carousel writes on a dedicated Page before enabling automation. |
| Facebook Stories | Experimental | Photo Stories and optional feed cross-posting have local checks. Verify the configured Page and Meta permissions separately before enabling Stories. |
| Video understanding, Veo, Stability edits, and vision | Experimental | Optional provider tools have input and credential boundaries. Shared asynchronous video and Stability operations remain administrator-only. Verify operation completion, media download, usage, and result quality with authorized providers. |
| Screenshot capture | Experimental | Tests verify that captures intercept requests and disable JavaScript. Dynamic sites may render incompletely. The production image must include Chromium for this feature. |
| Local media and private previews | Ready | Tests verify authenticated access, ownership, and cache headers. Facebook clients upload protected media as bytes. |
| S3-compatible media | Blocked | New storage writes use private object permissions. Validate the specific bucket, access policy, and backup restoration. Review historical object ACLs and public URLs before rollout. |
| Comment inbox, draft edits, and review policy | Ready | Scoped lists and edits work on fixtures. Criticism goes to review and spam is skipped. Comment pinning is an internal highlight. |
| Facebook comment ingestion, replies, likes, and engagement | Blocked | Mocks cover ingestion, own-reply exclusion, quota enforcement, duplicate prevention, and manual reconciliation. Confirm Meta scopes and API results for the connected Page. |
| Human engagement queue | Ready | Authenticated task queue supports proposed text, approval, scheduling, and completion tracking. The queue models human work rather than an unattended Group integration. |
| Persistent generation jobs | Ready | `test_jobs.py` checks idempotency, pre-start cancellation, per-account concurrency, broker loss, worker interruption, and safe error reporting. Paid results need authorized provider tests. |
| Dashboard and stored analytics | Ready | Fixture tests cover account dates, reply timestamps, sample selection, and ownership. The charts show actual followers when measured and label historical Page likes separately. |
| Live insights collection | Blocked | Confirm metrics and Page permissions on the test Page. Meta has deprecated several impression metrics. New media views have a different definition and need their own series. Missing impression samples are skipped. [Meta Page Insights reference](https://developers.facebook.com/docs/graph-api/reference/insights/) |
| Activity, alerts, recommendations, and CSV | Ready | The account-scoped Activity view surfaces job results and recovery. Recommendations use the latest snapshot per measured post with a minimum of three posts per format. CSV text is escaped for spreadsheets. Worker and credential warnings depend on observed signals. |
| Deployment, migrations, and backups | Blocked | CI and the disposable stack test repeatable migrations, Redis jobs, private media, and database/media restoration. Verify the final container images, target backups, TLS boundary, and dependency scans before release. |
| Mobile and accessibility | Blocked | Mobile navigation, responsive cards, keyboard focus, reduced motion, and a lazy Anime.js workflow view are implemented. Complete the signed production-build browser run and document measurements in `PERFORMANCE.md`. |
| Public signup, shared workspaces, other social networks, external alert delivery | Not implemented | These are outside this release. |

## API and stored state

- `/posts` and `/comments` accept bounded `limit`, `offset`, `q`, `status`, and ISO date filters. Posts return `revision` and accept `expected_revision`. Creation accepts an account-scoped `idempotency_key`.
- `/jobs` returns a durable job reference. Read `/jobs/{id}` for progress and the result. Cancel a queued request at `/jobs/{id}/cancel`. Interrupted jobs are reviewed before retrying.
- `/posts/{id}/reconcile` and `/comments/{id}/reconcile` record the result of an explicit Facebook check. A confirmed unsent item returns to a safe review state.
- `/account` contains timezone and quota settings. Its subroutes handle password changes, sessions, authenticator setup, and the security activity log. `/media-files/{key}` checks ownership on each request.
- `/operations/activity`, `/operations/alerts`, `/operations/recommendations`, and `/operations/export.csv` provide the new operational views. Alerts are acknowledged per account. The report uses one latest analytics snapshot per post and ISO timestamps.
- The migration runner records revisions in `schema_revisions`. Job, reply-attempt, generation usage, concurrency lease, and alert acknowledgement records persist across restarts.

Run the checks in [deployment and restoration](DEPLOYMENT.md) using disposable infrastructure. Live Meta writes and paid provider checks require authorized test accounts. Keep those checks separate from routine regression runs.
