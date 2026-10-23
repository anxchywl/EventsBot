# Student Events

Student Events is a campus event discovery and management platform with four current surfaces:

- a Telegram Mini App for students to discover and interact with events
- a Flutter Events module in NUmer for discovery, requests, moderation and analytics, with a standalone development host
- a Telegram bot for connecting groups, choosing dashboard categories, and opening event pages
- a web admin interface for users, groups, reviews, statistics, and audit history

Approved events are published to the Mini App and to auto-updating Telegram group dashboards. PostgreSQL is the durable source of truth; Redis supports sessions, rate limits, caches, realtime delivery, and staged uploads.

The NUmer module uses the host's Firebase identity. See the [production configuration](./docs/INFRASTRUCTURE.md#production-configuration) for bridge settings.

## Current user journeys

- Students authenticate from Telegram or with a verified NU email account, then browse, search, filter, favorite, register, share, set reminders, review, and manage friends.
- NUmer users submit events, respond to requested changes, edit their published events through a new moderation draft, and manage their requests.
- Administrators use Flutter for moderation and the Mini App admin area for user, group, review, statistics, and audit operations.
- Telegram group administrators add the bot, grant the required permissions, choose event categories, and receive one dashboard message, pinned when the bot has permission.
- Background workers deliver reminders and synchronize approved event state to Telegram messages and dashboards.

Public discovery shows approved, non-deleted events. Flutter users can also view their own submissions. Ordinary event deletion retains moderation, audit and analytics records through soft retirement.

## System map

```mermaid
flowchart LR
    Student["Student"] --> MiniApp["Telegram Mini App"]
    Student --> EmailAuth["NU email authentication"]
    Student --> NUmer["NUmer Events module"]
    Coordinator["Administrator"] --> NUmer
    Flutter["Standalone Flutter development host"]
    GroupAdmin["Telegram group administrator"] --> Bot["Telegram bot"]
    Admin["Administrator"] --> AdminWeb["Mini App admin interface"]

    MiniApp --> TelegramAuth["Telegram initData or session token"]
    EmailAuth --> SessionAuth["Email session"]
    Flutter --> NativeDevAuth["Debug-only native Flutter token"]
    Bot --> BotAuth["Telegram identity and role checks"]
    AdminWeb --> SessionAuth

    TelegramAuth --> API["FastAPI routes"]
    SessionAuth --> API
    NativeDevAuth --> API
    BotAuth --> Handlers["aiogram handlers"]

    API --> Services["Validation, authorization, and services"]
    Handlers --> Services
    Services --> PostgreSQL["PostgreSQL source of truth"]
    Services --> Redis["Redis sessions, limits, cache, SSE, staged covers"]

    PostgreSQL --> SyncWorker["Event synchronization worker"]
    PostgreSQL --> ReminderWorker["Reminder worker"]
    SyncWorker --> Telegram["Telegram event pages and dashboards"]
    ReminderWorker --> Telegram
    API --> SMTP["SMTP verification and reset delivery"]
    Redis --> MiniApp

    NUmer -->|"Firebase ID token"| API
```

End-to-end state flow:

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

## Telegram group setup

Students add the bot from NUmer's Events menu or the public `/add-to-group` page. Both open
a `startgroup` deep link that pre-selects only the Delete Messages and Pin Messages admin
rights. All group configuration happens in the group itself; NUmer does not control the bot.

1. The bot posts a setup panel in the group's admin's Telegram language (English, Russian or
   Kazakh). It explains what the bot does, what it can see, which rights it has and why, and
   how to remove it.
2. Without Delete Messages the panel says how to grant it and offers Check again.
3. With the right, Choose categories turns the panel into the category chooser. Done turns
   it into the pinned dashboard.
4. Only group administrators, including anonymous ones, and the global bot admins in
   `ADMIN_IDS` can use the buttons and `/settings`. Anyone can read How to remove.
5. `/settings` reopens the panel later, with Recreate dashboard once setup is finished. A
   set-up group hears from the bot again only if it loses a required right.
6. Removing the bot deletes the group's settings, so a re-added bot starts the setup again.
   When a group becomes a supergroup the settings move to the new chat ID and the dashboard
   is posted there. Membership, settings and migration updates for one chat are serialised
   with a PostgreSQL advisory lock. A chat gets at most five fresh welcome panels an hour.
7. Channels are recorded but get no panel, because it would reach every subscriber. The
   guided setup is for groups and supergroups.

Current bot commands:

```text
/start          open the bot menu in a private chat, or the setup panel in a group
/settings       open a group's setup panel as an administrator
/dashboard      recreate a connected group's dashboard
/register_chat  register a group manually as an administrator
```

Bot text for groups and the public page lives in `backend/locales/` (`en`, `ru`, `kz`).

Event submission and moderation bot routers remain in the repository for historical compatibility but are not registered at startup. The active management surface is Flutter.

## Architecture

| Layer | Technology |
| --- | --- |
| Bot | aiogram 3 |
| API and web | FastAPI and Uvicorn |
| Database | PostgreSQL, async SQLAlchemy, Alembic |
| Ephemeral state | Redis |
| Mini App | Vanilla JavaScript and CSS |
| Events feature | Flutter with the NUmer `numer_ui` package |
| Runtime | Docker Compose |

```text
events_bot/
  backend/         Python application and Alembic migrations
  frontend/        Telegram Mini App assets
  flutter_events/  Flutter feature and standalone development host
  docs/            canonical product and infrastructure references
  docker/          development and production containers
  deploy/          deployment and health-check scripts
  tests/           backend and frontend tests
```

## Local development

Prerequisites: Python 3.12+, `uv`, Docker with Compose, Flutter for the Events client, and a Telegram bot token. Run these commands from the repository root.

```bash
cp .env.example .env
docker compose -f docker/docker-compose.yml up -d postgres redis

(cd backend && uv sync --frozen)
backend/.venv/bin/alembic -c backend/alembic.ini upgrade head
PYTHONPATH=backend backend/.venv/bin/python -m app.main
```

Run the API separately when developing the Mini App or Flutter feature:

```bash
PYTHONPATH=backend backend/.venv/bin/uvicorn app.web.main:web_app --reload --port 8000
```

Detailed references:

- [Product behavior and business rules](./docs/PRODUCT.md)
- [Infrastructure, deployment, and recovery](./docs/INFRASTRUCTURE.md)
- [Flutter development and host integration](./flutter_events/README.md)
- [Repository rules](./AGENTS.md)
