# Student Events Infrastructure

Technical architecture, configuration, deployment, and recovery reference. Product rules are in [PRODUCT.md](./PRODUCT.md).

> **A push to Events `main` deploys to production after CI passes.** [GitHub Actions deploy job](../.github/workflows/ci.yml#L264-L286)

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

For standalone Flutter development, set `APP_ENV=development` and `FLUTTER_NATIVE_AUTH_ENABLED=true` in the isolated development environment. See [flutter_events/README.md](../flutter_events/README.md).

## Production configuration

Start from [`.env.example`](../.env.example). Production requires, at minimum:

- a valid `BOT_TOKEN` and sufficiently strong `SESSION_SECRET`
- PostgreSQL and Redis URLs reachable from both application containers
- `ADMIN_IDS`, public Mini App URL settings, and trusted proxy addresses appropriate to the deployment
- a Telegram media storage chat when cover uploads are enabled
- a real SMTP `EMAIL_HOST`. `EMAIL_HOST=console` requires `APP_ENV=development`. SMTP delivery logs omit recipients and server error text.
- `APP_ENV=production`, which production Compose sets for both application services.

Before the first deploy of this release, check the production `.env`. Replace `EMAIL_HOST=console` with the production SMTP host and remove all `FLUTTER_DEV_*` settings and the native-auth flag `FLUTTER_NATIVE_AUTH_ENABLED`. Production startup fails if console email or a Flutter development or native-auth flag is enabled.

Only the exact value `APP_ENV=development` enables development settings. An unset, empty or unrecognized value uses production guards. `LOG_LEVEL` controls logging verbosity.

With `FIREBASE_AUTH_ENABLED=true`, startup requires `FIREBASE_PROJECT_ID` and, outside development, `ACCOUNT_EVENTS_SECRET`. The production setup script checks both. Apply revisions `20261127_0001` and `20261128_0001` before enabling the bridge. Follow the [cutover checklist](../backend/SUPERAPP_BRIDGE.md#cutover-checklist).

Secrets must remain in the deployment environment or secret store. Do not place real keys, tokens, passwords, verification codes, reset codes, or personal data in source, CI output, or issue reports.

## Account events

NUmer sends signed account events to the web service's account events endpoint at `POST /internal/v1/account-events`. It takes no user session, is left out of the API description and skips the `/api/` rate limits. It requires an `X-Numer-Signature` header signed with `ACCOUNT_EVENTS_SECRET` (the value NUmer keeps as `ACCOUNT_EVENTS_SECRET_EVENTS`) and a timestamp within five minutes of server time. A missing, wrong or expired signature returns 401. An unset secret returns 503, and a failed transaction returns 500. The [account deletion rules](../backend/SUPERAPP_BRIDGE.md#account-deletion) cover successful delivery and which data is removed.

The web service caps request bodies at 150,000 bytes, including on the account events endpoint. Flutter cover uploads allow `MEDIA_MAX_UPLOAD_BYTES` plus 16,384 bytes for multipart overhead. The service returns 413 as soon as the body exceeds its limit. CORS preflight requests are answered before the service reads the body.

An `account.deleted` event for another issuer returns 503 without a processed record. The warning `account deletion ignored for another issuer: <event id>` identifies the delivery to check against `FIREBASE_PROJECT_ID`. NUmer retries failed deliveries for 72 hours and alerts if they remain undelivered.

Reconcile any mismatched deletions acknowledged before this behavior was introduced. Use the warning's `deleted_<uid>` event ID to find the `user_identities` row with that subject under the correct issuer and apply the [account deletion rules](../backend/SUPERAPP_BRIDGE.md#account-deletion). Follow the [deletion replay runbook](#replay-numer-account-deletions) after every restore.

## Deployment

The GitHub Actions deployment connects to the configured server checkout and runs [deploy/deploy.sh](../deploy/deploy.sh). The script:

1. checks migration safety and validates Compose configuration
2. fetches/builds the target application images
3. takes a PostgreSQL backup using the backup service and stops before migration if the dump fails verification
4. runs `alembic upgrade head` using the new image
5. starts or updates the Compose services without removing the existing containers first
6. runs readiness and migration-head checks, then records the healthy commit in the checkout's Git metadata

The application source is not modified to create cache-busting versions during deployment. Static URLs must be versioned by committed application behavior or image contents.

Run a deployment from the target release checkout:

```bash
bash deploy/deploy.sh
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

The deployed commit is stored at `git rev-parse --git-path events-deployed-events_bot` for the default Compose project. For the first upgrade of an existing installation, set `DEPLOY_PREVIOUS_REF` to the running release if the record is missing. The CI workflow supplies the checkout's previous commit for this initial upgrade.

If migration, service startup or health verification fails, the script rebuilds and restarts the recorded release and exits with a failure status. It keeps the database at its current revision. Rollback runs the candidate's healthcheck with `--skip-alembic` because the older image may lack the applied revision. PostgreSQL, Redis, web readiness, the Mini App shell and startup log checks still run. Set `ROLLBACK_ENABLED=false` when the database schema is incompatible with the previous application release. Use a reviewed recovery migration or restore the pre-deploy dump as appropriate.

## PostgreSQL backups

The backup service verifies each scheduled and pre-deploy dump with `pg_restore --list` before moving it into `BACKUP_LOCAL_PATH`. It keeps the local rotation controlled by `BACKUP_RETENTION_DAYS` (default 14). The service encrypts each verified dump with age, uploads it under `database/`, then downloads the ciphertext and compares its byte count and SHA-256 with the original and the stored metadata. After verification, it prunes EventsBot backup objects by their storage modification time.

### Owner setup

Create a private bucket on storage independent of the database host. Give the backup service permission to list the EventsBot prefix and put, get and delete its objects. Allow multipart uploads and aborts. On versioned storage, configure expiration of noncurrent versions and delete markers separately. Keep the age identity (private key) offline and accessible to the recovery owner.

Set these values in the production Compose environment using [.env.example](../.env.example):

| Variable | Value |
|---|---|
| `BACKUP_AGE_RECIPIENT` | age public recipient |
| `BACKUP_S3_ENDPOINT` | HTTPS S3-compatible endpoint |
| `BACKUP_S3_REGION` | signing region for the storage |
| `BACKUP_S3_BUCKET` | private backup bucket |
| `BACKUP_S3_ACCESS_KEY_ID` | scoped access key ID |
| `BACKUP_S3_SECRET_ACCESS_KEY` | scoped secret access key |
| `BACKUP_REMOTE_RETENTION_DAYS` | whole days from 1 to 9999, defaults to 30 |

After deployment, run the backup service once and look for `backup off-site verified`.

```bash
docker compose --env-file .env -p events_bot -f docker/docker-compose.prod.yml run --rm -T backup once
```

An off-site failure emits `ERROR off-site backup` on stderr and leaves a successful local backup and pre-deploy exit status intact. The file `<local backup path>/offsite/verified` is refreshed after upload verification and remote retention succeed. To monitor freshness, bind that subdirectory read-only into NUmer's monitor and add a `BACKUPS` entry `events-offsite|<mounted offsite directory>|26` for a daily backup. Alert on the backup service's stderr prefix for individual failures. Run the restore steps against a disposable database with the offline key before relying on the off-site copy.

### Restore an off-site dump

1. Keep Events public traffic and the bot paused during recovery. If the old database is accessible, take a final backup and privately export its deletion IDs and processing times before switching databases. Keep the old database available for comparison.

   ```sql
   SELECT id, processed_at FROM processed_account_events WHERE starts_with(id, 'deleted_');
   ```

2. In a private directory on a recovery machine with AWS CLI v2, age, `sha256sum` and PostgreSQL client tools, use read credentials for the bucket. Set `BACKUP_OBJECT_KEY` to the chosen `database/…dump.age` key and `BACKUP_AGE_IDENTITY_FILE` to the offline key file. With the storage variables above, run:

   ```bash
   set -eu
   umask 077
   metadata=$(
     AWS_ACCESS_KEY_ID="$BACKUP_S3_ACCESS_KEY_ID" \
     AWS_SECRET_ACCESS_KEY="$BACKUP_S3_SECRET_ACCESS_KEY" \
     AWS_RESPONSE_CHECKSUM_VALIDATION=when_required AWS_PAGER='' \
     aws --endpoint-url "$BACKUP_S3_ENDPOINT" --region "$BACKUP_S3_REGION" \
       s3api get-object --bucket "$BACKUP_S3_BUCKET" --key "$BACKUP_OBJECT_KEY" \
       --query '[ContentLength, Metadata.sha256]' --output text backup.dump.age 2>/dev/null
   ) || { echo 'Backup download failed' >&2; exit 1; }
   size=$(wc -c < backup.dump.age)
   checksum=$(sha256sum < backup.dump.age)
   test "$metadata" = "$(printf '%s\t%s' "$((size))" "${checksum%% *}")" ||
     { echo 'Backup size or checksum mismatch' >&2; exit 1; }
   age --decrypt --identity "$BACKUP_AGE_IDENTITY_FILE" --output backup.dump backup.dump.age
   pg_restore --list backup.dump >/dev/null
   ```

3. Restore into a new, empty PostgreSQL database using the matching PostgreSQL major version. Set `RESTORE_DB` to the new database and supply its connection through the libpq environment and password file. Check that the connection targets the recovery database before running:

   ```bash
   pg_restore --dbname="$RESTORE_DB" --no-owner --exit-on-error --single-transaction backup.dump
   ```

   Point the EventsBot deployment environment at the restored database and run the deployment's `alembic -c backend/alembic.ini upgrade head` command against it. Keep public access paused while starting only the web service needed to receive signed account events. Remove decrypted recovery files after verification and replay.

### Replay NUmer account deletions

1. Compare the pre-restore `processed_account_events` export with the restored table and collect every missing `deleted_<uid>` ID. Also compare the NUmer Firestore `accountEvents` ledger for `account.deleted` against the restored table. Include events from the backup's start time onward and earlier events missing in the restored snapshot, such as ones first delivered after the backup began. Use the UTC timestamp in the dump filename as the backup start time. When the old database is lost, use the NUmer ledger and account deletion records. NUmer expires delivered events after 90 days, so an older backup requires a complete independent deletion record before reopening Events.
2. For a failed NUmer event, set `GCLOUD_PROJECT` and `GOOGLE_APPLICATION_CREDENTIALS` for the intended project and dry-run `node scripts/requeue_account_events.js --id "$ACCOUNT_EVENT_ID"` from NUmer's `functions/` directory. Repeat with `--apply` if the listed failed targets should all be retried. For an acknowledged Events delivery, have the NUmer owner reopen just the Events target in a Firestore transaction for each ID missing from the restored table. Remove `deliveries.events` and `expiresAt`, set `status` to `pending`, and set `requeuedAt` and `nextAttemptAt` to the current time. Preserve the event ID, payload and other targets' delivery records. NUmer then sends a freshly signed delivery to Events. If the original event is unavailable, reconcile against the authoritative deletion record through the signed account event handler before reopening.
3. Check that NUmer marks each required Events delivery as delivered and that every expected deletion ID exists in the restored `processed_account_events` table. The handler writes that row in the same transaction as the deletion. Keep traffic paused if replay or reconciliation is incomplete. Once verified, reopen public traffic and restart the bot.

## Verification commands

Run [`./scripts/verify.sh`](../scripts/verify.sh) from the repository root for backend quality and coverage, deploy and script checks, Mini App tests and Flutter checks. [CI](../.github/workflows/ci.yml) also runs real PostgreSQL integration, validates Compose and builds production containers, and conditionally builds the Android release.
