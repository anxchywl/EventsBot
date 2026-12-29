# Student Events

Student Events is a campus event discovery and management platform with four current surfaces:

- a Telegram Mini App for students to discover and interact with events
- a Flutter Events module in NUmer for discovery, requests, moderation and analytics, with a standalone development host
- a Telegram bot for connecting groups, choosing dashboard categories, and opening event pages
- a web admin interface for users, groups, reviews, statistics, and audit history

Approved events are published to the Mini App and to auto-updating Telegram group dashboards. PostgreSQL is the durable source of truth; Redis supports sessions, rate limits, caches, realtime delivery, and staged uploads.

The NUmer module uses the host's Firebase identity. See the [production configuration](./docs/INFRASTRUCTURE.md#production-configuration) for bridge settings.

## Current user journeys

- Anyone can browse events. Students link Telegram to NUmer from the bot, Mini App or NUmer to save events, set reminders, review and add friends.
- NUmer users submit events, respond to requested changes, edit their published events through a new moderation draft, and manage their requests.
- Administrators use Flutter for moderation and the Mini App admin area for user, group, review, statistics, and audit operations.
- Telegram group administrators add the bot, grant the required permissions, choose event categories, and receive one dashboard message, pinned when the bot has permission.
- Background workers deliver reminders and synchronize approved event state to Telegram messages and dashboards.

Public discovery shows approved, non-deleted events. Flutter users can also view their own submissions. Ordinary event deletion retains moderation, audit and analytics records through soft retirement.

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
/link           link Telegram to NUmer in a private chat
/unlink         disconnect the NUmer account in a private chat
/settings       open a group's setup panel as an administrator
/categories     choose the event categories of a group
/dashboard      recreate a connected group's dashboard
/register_chat  register a group manually as an administrator
```

Bot text for groups and the public page lives in `backend/locales/` (`en`, `ru`, `kz`).
The bot sets its own description, command list and menu button from there at every start
(`backend/app/services/telegram/bot_profile.py`); only its name, picture and the Mini App short name
are set in BotFather.

Events are submitted and moderated in NUmer, and moderators can also decide on requests in the bot.

## Repository layout

```text
backend/         the server and the bot: FastAPI, aiogram, Alembic migrations
flutter_events/  the Events feature NUmer mounts, and its development host
frontend/        the Telegram Mini App
docker/          development and production containers
deploy/          deployment, backups and health checks
scripts/         checks and local data
tests/           server, database and Mini App tests
docs/            product, architecture and infrastructure
```

How the parts work together is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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
- [Architecture: the parts, the folders and the data flow](./docs/ARCHITECTURE.md)
- [Infrastructure, deployment, and recovery](./docs/INFRASTRUCTURE.md)
- [Flutter development and host integration](./flutter_events/README.md)
- [Repository rules](./AGENTS.md)
