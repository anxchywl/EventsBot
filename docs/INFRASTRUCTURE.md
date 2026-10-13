# Student Events Infrastructure

Technical architecture, configuration, deployment, and recovery reference. Product rules are in [PRODUCT.md](./PRODUCT.md).

## Runtime map

```mermaid
flowchart TB
    Internet["Telegram clients and HTTPS clients"] --> Proxy["Existing ingress proxy"]
    Proxy --> Web["FastAPI web container"]
    Telegram["Telegram Bot API"] <--> Bot["aiogram bot container"]
    Web --> DB["PostgreSQL"]
    Bot --> DB
    Web --> Redis["Redis"]
    Bot --> Redis
    Bot --> Sync["Event sync and reminder tasks"]
    Sync --> DB
    Sync --> Telegram
    Web --> SMTP["Production SMTP"]
    Media["Telegram media storage chat"] <--> Web
```

`web` serves the Mini App and API. `bot` runs Telegram polling, the event sync worker, dashboard sweeps, and reminder processing. Both use async SQLAlchemy against PostgreSQL and shared Redis. PostgreSQL is durable; Redis is recoverable support state.

NUmer mounts the Flutter package outside Docker. The Events API receives Firebase ID tokens from the NUmer module and native Flutter tokens from the standalone debug host. Production Compose defaults the Firebase bridge to off. See the [production configuration](#production-configuration) and [Firebase bridge](../backend/SUPERAPP_BRIDGE.md).

## Repository layout

```text
backend/         FastAPI, aiogram, services, models, and Alembic
frontend/        Telegram Mini App static assets
flutter_events/  Flutter feature and standalone host
docker/          development and production Compose definitions
deploy/          deployment and health-check scripts
tests/           backend and frontend checks
```

Python dependencies are defined by `backend/pyproject.toml` and locked in `backend/uv.lock`. Run backend tests with the backend virtual environment.

## Local setup

Prerequisites: Python 3.12+, `uv`, Docker with Compose, a Telegram bot token, and Flutter when working on the Events client. Run these commands from the repository root so the backend reads the root environment file.

```bash
cp .env.example .env
docker compose -f docker/docker-compose.yml up -d postgres redis

(cd backend && uv sync --frozen)
backend/.venv/bin/alembic -c backend/alembic.ini upgrade head
PYTHONPATH=backend backend/.venv/bin/python scripts/seed_categories.py
```

Run the processes in separate terminals:

```bash
PYTHONPATH=backend backend/.venv/bin/python -m app.main
```

```bash
PYTHONPATH=backend backend/.venv/bin/uvicorn app.web.main:web_app --reload --port 8000
```

For standalone Flutter development, use `LOG_LEVEL=DEBUG` and `FLUTTER_NATIVE_AUTH_ENABLED=true` only in the isolated development environment. See [flutter_events/README.md](../flutter_events/README.md).

## Production configuration

Start from [`.env.example`](../.env.example). Production requires, at minimum:

- a valid `BOT_TOKEN` and sufficiently strong `SESSION_SECRET`
- PostgreSQL and Redis URLs reachable from both application containers
- `ADMIN_IDS`, public Mini App URL settings, and trusted proxy addresses appropriate to the deployment
- a Telegram media storage chat when cover uploads are enabled
- real SMTP configuration; `EMAIL_HOST` is required by production Compose and console email is not a production delivery mode
- `LOG_LEVEL` other than `DEBUG`, with `FLUTTER_DEV_CORS`, `FLUTTER_DEV_DOCS`, and `FLUTTER_NATIVE_AUTH_ENABLED` unset or false

Enable the NUmer Firebase bridge only after the cutover checklist in [SUPERAPP_BRIDGE.md](../backend/SUPERAPP_BRIDGE.md): `FIREBASE_AUTH_ENABLED=true` requires `FIREBASE_PROJECT_ID` and, unless `LOG_LEVEL=DEBUG`, `ACCOUNT_EVENTS_SECRET`; both services refuse to start without them, and `deploy/setup-server.sh` checks both. Apply revisions `20261127_0001` (user identities) and `20261128_0001` (account events) before enabling the bridge.

Secrets must remain in the deployment environment or secret store. Do not place real keys, tokens, passwords, verification codes, reset codes, or personal data in source, CI output, or issue reports.

## Account events

NUmer sends signed account events to the web service's account events endpoint at `POST /internal/v1/account-events`. It takes no user session, is left out of the API description and skips the `/api/` rate limits. It accepts only a body signed in `X-Numer-Signature` with `ACCOUNT_EVENTS_SECRET` (the value NUmer keeps as `ACCOUNT_EVENTS_SECRET_EVENTS`) and at most five minutes from server time, and answers 204. Event IDs are recorded once, including for `account.disabled`, which only records the event. A missing or wrong signature gets 401, an unset secret 503, and a failed transaction 500, which NUmer retries for 72 hours. What is deleted and what stays is in [SUPERAPP_BRIDGE.md](../backend/SUPERAPP_BRIDGE.md#account-deletion).

An `account.deleted` event for another issuer is acknowledged and logged as `account deletion ignored for another issuer: <event id>`. That usually means `FIREBASE_PROJECT_ID` is wrong. NUmer does not resend an acknowledged event, so after fixing the project id, find those lines in the web logs and handle each account by hand: the event id is `deleted_<uid>`, and the account is the `user_identities` row with that `provider_subject` under the correct issuer. Apply the rules in SUPERAPP_BRIDGE.md to it. Handled event ids stay in `processed_account_events`. A database backup taken before a deletion still holds the deleted user until it ages out, and restoring it brings them back; NUmer does not resend a delivered event.

## Deployment

The GitHub Actions deployment connects to the configured server checkout and runs [deploy/deploy.sh](../deploy/deploy.sh). The script:

1. checks migration safety and validates Compose configuration
2. fetches/builds the target application images
3. runs `alembic upgrade head` using the new image
4. starts or updates the Compose services without removing the existing containers first
5. runs readiness and migration-head checks

The application source is not modified to create cache-busting versions during deployment. Static URLs must be versioned by committed application behavior or image contents.

Production uses:

```bash
docker compose \
  --env-file .env \
  -p events_bot \
  -f docker/docker-compose.prod.yml \
  up -d --build
```

The ingress proxy uses the external Compose network to reach the `events-web` service.

## Health and readiness

- `/health` is process liveness.
- `/health/ready` verifies required dependencies and is the deployment/readiness target.
- The production web container health check requires `/health/ready` to return a ready result.
- [deploy/deploy-healthcheck.sh](../deploy/deploy-healthcheck.sh) checks readiness and verifies that Alembic reports the current revision at all heads.

A healthy process is not sufficient evidence that Telegram delivery, SMTP, or every product journey works. Those integrations need isolated staging checks.

## Migrations and rolling compatibility

- Run migrations before new containers serve traffic.
- Migrations must be additive and compatible with the currently running image during the deployment window.
- Destructive column/table changes require an expand-and-contract sequence across separate releases.
- `alembic current --check-heads` must pass after deployment.
- Never downgrade a production database automatically as part of application rollback. Roll back application code only when the migrated schema is backward-compatible; otherwise use an explicitly reviewed recovery migration.

## Workers and failure recovery

Event synchronization jobs are durable PostgreSQL rows. Workers claim them with row locks and `SKIP LOCKED`. A processing lease prevents one instance from resetting another instance's active job; jobs older than five minutes are returned to pending. Failed jobs retain attempts and error details for inspection.

Reminder rows are also claimed with row locks. Delivery success, failure, and event-driven cancellation are persisted. Telegram has no application idempotency key, so a crash after Telegram accepts a request but before the database commit can cause duplicate delivery. Later dashboard refreshes reconcile stored message state; operators should inspect failed/stale jobs rather than deleting records.

Pending Telegram link codes live at `telegram_link:<code>` for 600 seconds. Each record has the NUmer issuer, subject and verified email if available. The web service writes them and the bot reads and consumes them, so both need the same Redis database.

Redis loss invalidates sessions, ephemeral staged covers and pending Telegram link codes, interrupts SSE/pub-sub, and temporarily affects rate limiting and caches. Authentication paths fail closed with `503` when their Redis protection is unavailable. Durable event and audit state remains in PostgreSQL.

PostgreSQL unavailability makes the application unready. Services should restart through Compose after the database recovers; transaction rollback prevents partial database commits.

## Inspection and recovery

Read-only operational inspection:

```bash
docker compose --env-file .env -p events_bot -f docker/docker-compose.prod.yml ps
docker compose --env-file .env -p events_bot -f docker/docker-compose.prod.yml logs --tail=200 events-web bot
bash deploy/deploy-healthcheck.sh
```

Set `KNOWN_GOOD_REF` to a known compatible reference before rolling back:

```bash
git checkout "$KNOWN_GOOD_REF"
bash deploy/deploy.sh
```

This does not roll the database back. Confirm migration compatibility before using it.

The `20261128_0001` migration (account events) only adds a table and the removed user row, and the previous release runs on it unchanged, but the previous image does not know the revision, so the automatic rollback of `deploy/deploy.sh` ends in a failed `alembic current --check-heads`. Take a backup right before deploying that release:

```bash
docker compose --env-file .env -p events_bot -f docker/docker-compose.prod.yml exec -T backup /usr/local/bin/backup.sh once
```

A missing `ACCOUNT_EVENTS_SECRET` with the bridge enabled prevents the migration from running. If the deploy fails after the migration, prefer fixing forward. To return to the previous release, set `CURRENT_RELEASE_REF` and `PREVIOUS_RELEASE_REF`. Downgrade with the current release image, then deploy the previous reference. The downgrade refuses while an event belongs to the removed user. Restore the backup in that case.

```bash
git checkout "$CURRENT_RELEASE_REF"
docker compose --env-file .env -p events_bot -f docker/docker-compose.prod.yml build events-web
docker compose --env-file .env -p events_bot -f docker/docker-compose.prod.yml run --rm events-web alembic -c backend/alembic.ini downgrade 20261127_0001
git checkout "$PREVIOUS_RELEASE_REF"
bash deploy/deploy.sh
```

The production backup service writes scheduled PostgreSQL dumps to a host-mounted directory, checks that each dump can be listed, and expires older dumps after a successful backup. The production owner handles off-host copies, encryption, restore-time targets and restore drills.

## Verification commands

Backend:

```bash
cd backend
uv sync --frozen --extra dev --no-install-project
.venv/bin/pytest ../tests/backend --cov=app --cov-report=term-missing:skip-covered --cov-fail-under=30 -q
```

Frontend:

```bash
cd frontend
npm ci
npm test
```

Flutter:

```bash
cd flutter_events
flutter pub get
dart format --output=none --set-exit-if-changed lib test
flutter analyze --no-pub
flutter test --no-pub
```

See [CI](../.github/workflows/ci.yml) for the remaining checks, including real PostgreSQL integration, migration safety, container validation and a conditional Android release build. Passing checks demonstrate only the covered behavior; staging is still required for SMTP, Telegram permissions/rate limits, multi-instance recovery, and ingress behavior.
