# Architecture

How Events is built: its parts, its folders and the way a request travels. What it does is in
[PRODUCT.md](PRODUCT.md), how to run and deploy it in [INFRASTRUCTURE.md](INFRASTRUCTURE.md) and
the rules for changing it in [AGENTS.md](../AGENTS.md).

## The parts

```mermaid
flowchart LR
    Student["Student"] --> MiniApp["Telegram Mini App"]
    Student --> NUmer["NUmer Events module"]
    Coordinator["Administrator"] --> NUmer
    Flutter["Standalone Flutter development host"]
    GroupAdmin["Telegram group administrator"] --> Bot["Telegram bot"]
    Admin["Administrator"] --> AdminWeb["Mini App admin interface"]

    MiniApp --> TelegramAuth["Telegram initData and signed session"]
    Flutter --> NativeDevAuth["Debug-only native Flutter token"]
    Bot --> BotAuth["Telegram identity and role checks"]
    AdminWeb --> TelegramAuth

    TelegramAuth --> API["FastAPI routes"]
    NativeDevAuth --> API
    BotAuth --> Handlers["aiogram handlers"]

    API --> Services["Validation, authorization, and services"]
    Handlers --> Services
    Services --> PostgreSQL["PostgreSQL source of truth"]
    Services --> Redis["Redis link codes, limits, cache, SSE, staged covers"]

    PostgreSQL --> SyncWorker["Event synchronization worker"]
    PostgreSQL --> ReminderWorker["Reminder worker"]
    SyncWorker --> Telegram["Telegram event pages and dashboards"]
    ReminderWorker --> Telegram
    Redis --> MiniApp

    NUmer -->|"Firebase ID token"| API
```

| Part | Where | Built with |
| --- | --- | --- |
| API and web | `backend/app/web/` | FastAPI and Uvicorn |
| Bot | `backend/app/handlers/` | aiogram 3 |
| Database | `backend/app/models/`, `backend/alembic/` | PostgreSQL, async SQLAlchemy, Alembic |
| Short-lived state | `backend/app/web/cache.py`, `realtime.py` | Redis |
| Events in NUmer | `flutter_events/` | Flutter with the NUmer `numer_ui` package |
| Mini App | `frontend/static/` | plain JavaScript and CSS |
| Containers | `docker/`, `deploy/` | Docker Compose |

The web service and the bot are two processes of one Python application. They share the
services, the models and the database.

Both linking directions use `services/accounts/telegram_account_links.py`. The initiating
side stores a short-lived code in Redis. The other side previews and confirms it.
Only confirmation consumes the code and joins accounts in PostgreSQL. The public
`/numer/{code}` page only opens the NUmer deep link. See the [identity bridge](IDENTITY_BRIDGE.md#telegram-link).

Mini App sessions identify a Telegram user. `User.has_identity` checks for a
`user_identities` row in the same query as the user. Account guards, public reviews,
friends and admin counts use that check. The Mini App still receives `is_verified`
in session and profile responses.

## How a request travels

```text
client or Telegram update
  -> authentication and authorization
  -> FastAPI route or bot handler
  -> schema validation and rate limiting
  -> service and transaction
  -> PostgreSQL
  -> Redis invalidation or realtime signal
  -> worker and Telegram delivery when required
  -> refreshed client or Telegram-visible result
```

PostgreSQL is the source of truth. Redis can be lost: it holds sessions, limits, caches and live
updates, nothing that cannot be made again.

## The server

```text
backend/app/
  main.py        starts the bot
  config.py      every setting
  handlers/      bot commands and buttons, thin
  middlewares/   what runs around each handler
  web/
    main.py      starts the API
    routers/     one file per group of endpoints, thin
    schemas.py   what requests and answers look like
    auth.py      Mini App sessions
  services/      the rules of the product
  models/        the tables
  db/            engine and sessions
```

A router or a handler checks who is asking and what they sent, then calls a service. The rules
live in `services/`, sorted by subject:

| Folder | Holds |
| --- | --- |
| `accounts/` | Telegram links and offers, nicknames, account joins and deletion |
| `catalog/` | events, moderation, covers, analytics |
| `social/` | the Going list, favorites, friends, reviews |
| `telegram/` | groups, dashboards, event cards and their sync |
| `reminders.py`, `reminder_delivery.py` | planning and sending reminders |
| `rate_limit.py`, `heartbeat.py` | limits and signs of life, used by all of them |

`tests/backend/` has the same folders, plus `reminders/` and `operations/` for deploys, health and
settings. `tests/integration/` runs against a real PostgreSQL.

## The Flutter feature

```text
flutter_events/lib/
  events_host.dart   the public entry NUmer imports
  main.dart          the development host
  core/              network, session, cache and reminders
  models/            what the API returns
  features/          one folder per screen or flow
  l10n/              English, Russian and Kazakh texts
```

NUmer gives the feature an account token and the feature talks to the API itself. How the token
is checked is in [IDENTITY_BRIDGE.md](IDENTITY_BRIDGE.md).

## Work in the background

The bot process also keeps event cards and dashboards up to date, sends reminders and checks every
dashboard regularly. Jobs are rows in PostgreSQL that a worker claims with a lock, so a crash
loses nothing and two workers never do the same job at once. Failure and recovery are in
[INFRASTRUCTURE.md](INFRASTRUCTURE.md#workers-and-failure-recovery).
