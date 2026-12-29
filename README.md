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

Students add the bot from NUmer's Events menu or the public `/add-to-group` page. Both open a
plain `startgroup` link. The bot works as an ordinary member and needs no admin rights.

1. As soon as it is added, the bot posts one list of coming events with all categories on and
   keeps it up to date. New events follow as cards without a sound.
2. A press on a title shows the event to that person only. `/events` does the same with the
   whole list, for everyone in the group.
3. The Settings button under the list and `/settings` are for group administrators, including
   anonymous ones, and the bot admins in `ADMIN_IDS`. Only they see the answer. It chooses
   categories, posts the list again or removes it.
4. The bot pins the list only if it was given that right; otherwise an admin can pin it by hand.
5. Removing the bot deletes the group's settings. When a group becomes a supergroup the settings
   and the list move to the new chat ID. Updates for one chat are serialised with a PostgreSQL
   advisory lock.
6. Channels are recorded without a list, because it would reach every subscriber.

Current bot commands:

```text
/start     open the bot menu in a private chat
/link      link Telegram to NUmer in a private chat
/unlink    disconnect the NUmer account in a private chat
/events    see the coming events of a group, visible to the sender only
/settings  choose the categories of a group as an administrator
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
