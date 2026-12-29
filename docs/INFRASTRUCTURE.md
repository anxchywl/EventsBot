# Student Events Infrastructure

Technical architecture, configuration, deployment, and recovery reference. Product rules are in [PRODUCT.md](./PRODUCT.md).

> **A push to Events `main` deploys to production** once every check passed, when something outside `flutter_events/` and the docs changed and the repository variable `DEPLOY_ENABLED` is `true`. [Workflow](../.github/workflows/ci.yml)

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
    Web --> Telegram
    Media["Telegram media storage chat"] <--> Web
```

`web` serves the Mini App and API. `bot` runs Telegram polling, the event sync worker, dashboard sweeps, and reminder processing. Both use async SQLAlchemy against PostgreSQL and shared Redis. PostgreSQL is durable; Redis is recoverable support state.

NUmer mounts the Flutter package outside Docker. The Events API receives Firebase ID tokens from the NUmer module and native Flutter tokens from the standalone debug host. Production Compose defaults the Firebase bridge to off. See the [production configuration](#production-configuration) and [Firebase bridge](IDENTITY_BRIDGE.md).

The folders are described in [ARCHITECTURE.md](ARCHITECTURE.md#the-server). Python dependencies are defined by `backend/pyproject.toml` and locked in `backend/uv.lock`.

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
- `APP_ENV=production`, which production Compose sets for both application services.

Set `MINIAPP_BASE_URL` to the public HTTPS address. Route `/numer/` and
`/api/flutter/auth/telegram-offers/` on that origin to the web service. Disable path
and query logging for these requests at the proxy and in monitoring. Keep Uvicorn
access logs off in production. The public page requires no external assets.
The NUmer host handles `numer://t/{code}` and asks for confirmation before posting.
Both directions require the Firebase bridge. Redis must support atomic `GETDEL`.

Remove Flutter development flags from production, including `FLUTTER_NATIVE_AUTH_ENABLED`.
The Mini App no longer requires mail delivery.

Only the exact value `APP_ENV=development` enables development settings. An unset, empty or unrecognized value uses production guards. `LOG_LEVEL` controls logging verbosity.

With `FIREBASE_AUTH_ENABLED=true`, startup requires `FIREBASE_PROJECT_ID` and, outside development, `ACCOUNT_EVENTS_SECRET`. The production setup script checks both. Apply revisions `20261127_0001` to `20261228_0001` before enabling the bridge. Follow the [cutover checklist](IDENTITY_BRIDGE.md#cutover-checklist).

Secrets must remain in the deployment environment or secret store. Do not place real keys, tokens, passwords, link codes, or personal data in source, CI output, or issue reports.

## Account events

NUmer sends signed account events to the web service's account events endpoint at `POST /internal/v1/account-events`. It takes no user session, is left out of the API description and skips the `/api/` rate limits. It requires an `X-Numer-Signature` header signed with `ACCOUNT_EVENTS_SECRET` (the value NUmer keeps as `ACCOUNT_EVENTS_SECRET_EVENTS`) and a timestamp within five minutes of server time. A missing, wrong or expired signature returns 401. An unset secret returns 503, and a failed transaction returns 500. The [account deletion rules](IDENTITY_BRIDGE.md#account-deletion) cover successful delivery and which data is removed.

The web service caps request bodies at 150,000 bytes, including on the account events endpoint. Flutter cover uploads allow `MEDIA_MAX_UPLOAD_BYTES` plus 16,384 bytes for multipart overhead. The service returns 413 as soon as the body exceeds its limit. CORS preflight requests are answered before the service reads the body.

An `account.deleted` event for another issuer returns 503 without a processed record. The warning `account deletion ignored for another issuer: <event id>` identifies the delivery to check against `FIREBASE_PROJECT_ID`. NUmer retries failed deliveries for 72 hours and alerts if they remain undelivered.

Reconcile any mismatched deletions acknowledged before this behavior was introduced. Use the warning's `deleted_<uid>` event ID to find the `user_identities` row with that subject under the correct issuer and apply the [account deletion rules](IDENTITY_BRIDGE.md#account-deletion). Follow the [deletion replay runbook](#replay-numer-account-deletions) after every restore.

## Deployment

The checks run only for the part that changed: the server (`backend/`, `frontend/`, `docker/`, `deploy/`, `scripts/`, `tests/`) or the app package (`flutter_events/`). A change to the package alone never touches the server. After a failure outside the code, start the workflow by hand on `main` to deploy again.

The deploy job connects to the configured server checkout, takes the exact commit the checks ran on and runs [deploy/deploy.sh](../deploy/deploy.sh). The host has one deploy lock for all modules, so two never build at once. The script:

1. checks migration safety and validates Compose configuration
2. fetches/builds the target application images
3. takes a PostgreSQL backup using the backup service and stops before migration if the dump fails verification
4. runs `alembic upgrade head` using the new image
5. starts or updates the Compose services without removing the existing containers first
6. runs readiness and migration-head checks, then records the healthy commit in the checkout's Git metadata
7. removes older per-commit web image tags after a healthy deployment with a known, different previous release, keeping any tag another Compose project in the same checkout recorded

Deployments build the web image as `events-bot-web:<commit>`. Cleanup keeps the current and previous deployed commits for recovery and rollback. It skips same-commit redeploys and deployments without a known previous release. Docker removal is non-forced, and cleanup failures produce warnings after the deployment has succeeded.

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

A healthy process is not sufficient evidence that Telegram delivery, NUmer deep links, or every product journey works. Those integrations need isolated staging checks.

## Migrations and rolling compatibility

- Run migrations before new containers serve traffic.
- Migrations must be additive and compatible with the currently running image during the deployment window.
- Destructive column/table changes require an expand-and-contract sequence across separate releases.
- `alembic current --check-heads` must pass after deployment.
- Never downgrade a production database automatically as part of application rollback. Roll back application code only when the migrated schema is backward-compatible; otherwise use an explicitly reviewed recovery migration.

## Workers and failure recovery

Event synchronization jobs are durable PostgreSQL rows. Workers claim them with row locks and `SKIP LOCKED`. A processing lease prevents one instance from resetting another instance's active job; jobs older than five minutes are returned to pending. A failed job is tried ten times over about three hours, with growing waits in `next_attempt_at`, then logged as given up. Each delivered card is saved at once, so a retry posts only the missing ones. Completed and given up jobs are deleted after 30 days.

The bot container is healthy while its card and reminder loops leave a sign of life at least every ten minutes (`python -m app.services.heartbeat`). The web container waits ten seconds for open streams when it stops. Each container keeps three log files of 10 MB.

The bot keeps the updates Telegram collected while it was down. Reminder rows are also claimed with row locks. Delivery success, failure, and event-driven cancellation are persisted. When a person has blocked the bot, their Going reminders return to NUmer. Telegram has no application idempotency key, so a crash after Telegram accepts a request but before the database commit can cause duplicate delivery. Later dashboard refreshes reconcile stored message state; operators should inspect failed/stale jobs rather than deleting records.

Pending Telegram link codes live at `telegram_link:<code>` for 600 seconds. Each record has the NUmer issuer, subject, and verified email and name if available. The web service writes them and the bot reads and consumes them, so both need the same Redis database.

Redis loss invalidates stream tickets, ephemeral staged covers and pending Telegram links and offers, interrupts SSE/pub-sub, and temporarily affects rate limiting and caches. Authentication paths fail closed with `503` when their Redis protection is unavailable. Durable event and audit state remains in PostgreSQL.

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

The backup service checks each scheduled and pre-deploy dump with `pg_restore --list` before moving it into `BACKUP_LOCAL_PATH`. `BACKUP_RETENTION_DAYS` controls local rotation and defaults to 14. The service encrypts each verified dump with age, uploads it under `database/`, then downloads the ciphertext and compares its byte count and SHA-256 with the original and the stored metadata.

Remote pruning keeps the newest `BACKUP_REMOTE_KEEP` EventsBot dumps by UTC filename timestamp, regardless of age. Older dumps beyond that floor are eligible for deletion once they exceed `BACKUP_REMOTE_RETENTION_DAYS`. When the local clock is more than one hour ahead of the verified object's storage `LastModified`, the service writes `ERROR off-site backup: BACKUP OFFSITE PRUNE SKIPPED` to stderr and still records the verified copy. Missing or invalid `LastModified` fails the off-site step before any deletion.

### Owner setup

Create a private bucket on storage independent of the database host. Enable object versioning or Object Lock. Give the backup service permission to list the EventsBot prefix and put, get, and delete current objects there, including multipart upload and abort permissions. Keep version deletion, bypass of retention, and retention-policy changes out of the backup credentials. Set lifecycle expiration for noncurrent versions and delete markers according to the recovery policy. Keep the age identity offline, including older identities until their backups expire.

Set these values in the production Compose environment using [.env.example](../.env.example).

| Variable | Value |
|---|---|
| `BACKUP_AGE_RECIPIENT` | age public recipient |
| `BACKUP_S3_ENDPOINT` | HTTPS S3-compatible endpoint |
| `BACKUP_S3_REGION` | signing region for the storage |
| `BACKUP_S3_BUCKET` | private backup bucket |
| `BACKUP_S3_ACCESS_KEY_ID`, `BACKUP_S3_SECRET_ACCESS_KEY` | scoped backup credentials |
| `BACKUP_REMOTE_RETENTION_DAYS` | whole days from 1 to 9999, default 30 |
| `BACKUP_REMOTE_KEEP` | positive minimum copy count, default 7 |

After deployment, run the backup service once and look for `backup off-site verified`.

```sh
docker compose --env-file .env -p events_bot -f docker/docker-compose.prod.yml run --rm -T backup once
```

The backup service and its one-off containers have a 256 MB memory limit. Exercise scheduled and pre-deploy backups in staging with a representative dump and remote object count. Check that encryption, upload, readback, and retention finish within that limit. Run an off-site restore against a disposable PostgreSQL cluster with the offline key before relying on the remote copy.

An off-site failure emits `ERROR off-site backup` on stderr, with a short redacted diagnostic for tool failures. A verified local dump still counts as a successful pre-deploy backup. PostgreSQL dump diagnostics stay in the service logs. The file `<local backup path>/offsite/verified` is refreshed after upload verification and any applicable pruning. Bind that subdirectory read-only into NUmer's monitor and add `events-offsite|<mounted offsite directory>|26` for a daily backup. Alert on the stderr prefix for individual failures.

### Restore an off-site dump

Use the Events deployment checkout and the destination engine. Suspend deploys and any external database writers throughout recovery. Public ingress can stay open during snapshot validation. Pause ingress after a successful `prepare` and keep it paused until service health has been verified after restart. Use Docker Compose v2, Git, POSIX sh, Python 3.11 or newer, AWS CLI v2, and age on the recovery machine. The running PostgreSQL container supplies the matching PostgreSQL client tools. Use a new absolute path for the private workspace, with space for the ciphertext, a temporary decrypted dump during `prepare` and `install`, and the optional safety dump. Allow room in PostgreSQL for both the live and restored databases.

- The script uses the `events-deployed-<project>` Git metadata record, which is `events-deployed-events_bot` for the default project. Keep the corresponding `events-bot-web:<commit>` image from a deployment that includes the offline replay command. The script uses that image with pulling disabled. Set `ENV_FILE`, `COMPOSE_FILE`, or `COMPOSE_PROJECT_NAME` if the deployment uses overrides.
- Export `BACKUP_S3_ENDPOINT`, `BACKUP_S3_REGION`, `BACKUP_S3_BUCKET`, and `BACKUP_OBJECT_KEY` for the chosen `database/…dump.age` object. The filename timestamp is UTC. For a retained object version, also set `BACKUP_OBJECT_VERSION_ID` and allow the recovery identity to read object versions.
- Export `RESTORE_S3_CREDENTIALS_FILE` with the path to a separate read-only recovery credentials file. Create the file with mode `0600` outside the checkout. Use a private editor or a secret manager to populate the AWS INI `[default]` section with `aws_access_key_id`, `aws_secret_access_key`, and, for temporary credentials, `aws_session_token`. Pass only the path through the shell. Remove the temporary file after `prepare` succeeds.
- Set `BACKUP_AGE_IDENTITY_FILE` to the offline key file for both `prepare` and `install`. Reserve `events_restore_candidate` and `events_restore_previous` in this cluster. Both names must be available before installation.

Run each command as a separate process. Set `workspace` to the private path.

```sh
./deploy/restore_offsite.sh prepare "$workspace"
```

`prepare` checks the ciphertext's stored size and SHA-256, decrypts it in temporary storage, and validates the archive with `pg_restore --list`. It removes the temporary plaintext before stopping the web service, bot, and backup service. It then saves a verified local safety dump and a private export of the live database's processed deletion IDs. If the old database is unreadable, set `EVENTS_SKIP_PRE_RESTORE=1` and account for the missing live export during reconciliation. PostgreSQL itself must be running. The workspace keeps the encrypted recovery copy and records the live database name and deployed ref. Use a fresh workspace path if snapshot validation fails and you need to retry.

### Replay NUmer account deletions

Set `NUMER_FUNCTIONS_DIR` to NUmer's `functions` directory with Node.js and its dependencies installed. Set `GCLOUD_PROJECT` to the Firebase project configured for Events and use Firebase Admin Application Default Credentials with read access to its Firestore ledger.

```sh
./deploy/restore_offsite.sh export "$workspace"
```

`export` reads all retained `account.deleted` records for the Events issuer, validates the `deleted_<uid>` IDs against their subjects, and merges them with the live database export. Review the private `deletions.json` before installing. The export must cover every deletion since the snapshot and any earlier deletion absent from it. NUmer expires fully delivered ledger records after 90 days. If the two sources leave a gap, recover the missing IDs from the authoritative deletion records and add them to the private JSON array before installing. Leave Firestore unchanged and refresh the export if more deletions arrive before installation.

### Swap the database

```sh
./deploy/restore_offsite.sh install "$workspace"
```

1. The script confirms the deployed ref and live database name still match `prepare`. It decrypts the snapshot in temporary storage and verifies the archive again. It then ensures the writers are stopped, creates `events_restore_candidate` from `template0`, and restores the dump into it.
2. The deployed web image reads the candidate's `alembic_version` and requires each recorded revision to appear in its own migration history before running `upgrade head`. It verifies the resulting migration head and the export's Firebase issuer, then replays missing deletion IDs through the same deletion transaction used by the account events handler. Events already processed in the snapshot are safe to include.
3. With web, bot, backup and other database clients still disconnected, the script renames the live database to `events_restore_previous` and `events_restore_candidate` to the original live name in one PostgreSQL transaction. `POSTGRES_DB` stays the same. A failed rename rolls both changes back. The script removes the decrypted download and leaves ingress, web, bot, and backup paused.

After a failed install, the candidate database may remain for inspection. Check which names exist before retrying. A successful swap keeps the old database under `events_restore_previous`. Retain it and the private safety dump until the recovery owner accepts the result. While still offline, verify the database at the original live name has the expected migration head, event data and processed deletion IDs. Reconcile deletions that arrived during recovery. Run the restart command printed by `install` from the same directory, verify service health, and reopen ingress. Remove the private workspace when recovery is complete.

## Verification commands

Run [`./scripts/verify.sh`](../scripts/verify.sh) from the repository root for backend quality and coverage, deploy and script checks, Mini App tests and Flutter checks. [CI](../.github/workflows/ci.yml) also runs real PostgreSQL integration, validates Compose and builds production containers, and conditionally builds the Android release.
