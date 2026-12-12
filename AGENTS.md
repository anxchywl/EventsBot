# Agents

Rules for AI models working in this repo.

NUmer mounts the online Events module from the EventsBot tag pinned in the host's
package manifest. The Telegram bot and Mini App also run independently.

**Sources of truth:**

- Product rules and features: `docs/PRODUCT.md`
- Infrastructure and ops: `docs/INFRASTRUCTURE.md`
- This file: agent coding rules (mandatory)

---

## Architecture

```text
backend/app/
  handlers/        # bot commands and callbacks — thin, delegate to services
  models/          # SQLAlchemy models
  services/        # business logic — events, chats, dashboards
  web/
    routers/       # FastAPI route handlers
    schemas.py     # Pydantic request/response models
    auth.py        # Mini App session validation
  db/              # async engine and session setup
  middlewares/     # aiogram middleware
  config.py        # all env settings — no hardcoded values elsewhere
  localization.py  # shared bot text
  main.py          # bot entrypoint
backend/alembic/   # migrations — run after every model change
frontend/static/   # Mini App static assets
flutter_events/    # Events feature and standalone development host
tests/backend/     # backend tests
tests/frontend/    # frontend tests
tests/integration/ # real PostgreSQL tests
```

Data flow: `Handler → Service → SQLAlchemy model → PostgreSQL`  
Web flow: auth dependency → route → services and SQLAlchemy → PostgreSQL

---

## NUmer host

- The host imports the public entries `flutter_events/lib/app.dart` and
  `flutter_events/lib/events_host.dart`. The package keeps its own layering and
  never imports NUmer.
- NUmer owns identity, locale, theme and navigation chrome. It passes the API
  base URL and opens `EventsFeature`, which draws its own scrolling header. The
  title opens Upcoming, Past and My events, plus Requests and Analytics for
  administrators. Keep initialization lazy.
- NUmer supplies the reminder implementation for Upcoming and notifications.
  `initialEventToken` opens a specific event. The Telegram icon in My
  events links and unlinks through the feature's own pop-up; it needs `openLink`,
  which also opens registration pages. `accountAction` replaces the icon, and
  `requestEventsTelegramLink` and `eventsTelegramLinked` remain for a host that
  passes one.
- Keep `numer_ui` pinned by git tag (`numer-ui-v<version>`) in
  `flutter_events/pubspec.yaml`. Make shared token and component changes in
  the NUmer repository. Follow NUmer's DESIGN.md sections 1 and 9. New UI uses
  Numer tokens and components. Existing compatibility colours resolve through
  the host's colour scheme using the section 9 mapping. Add no colours, radii,
  fonts or icon packages. Give every icon-only control a tooltip or semantics label.

## Identity and account events

- `EventsHostSession` in `flutter_events/lib/core/host_session.dart` supplies
  `idToken({forceRefresh})`, `accountId` and `onSessionExpired`. Await the
  provider before every authenticated request and keep the Firebase ID token
  only for that request. Key session state on the Firebase uid. An account
  switch clears the previous account's cached data.
- The HTTP client calls `onSessionExpired` once on a 401 for the current
  account. If it returns true, retry once with a fresh provider call. If it
  returns false or the retry also returns 401, expire the Events session.
- The production Flutter identity adapter uses `numer_identity` in
  `backend/app/web/firebase_bridge.py`. Enable it with
  `FIREBASE_AUTH_ENABLED=true` and `FIREBASE_PROJECT_ID`. Outside development it also
  requires `ACCOUNT_EVENTS_SECRET`. The backend refuses Flutter development
  flags, including native Flutter authentication, unless `APP_ENV=development`.
  NUmer users can read with any valid token. Flutter writes require a verified
  email claim in the current token.
  Telegram and university email remain separate Mini App sign-in methods.
- `backend/app/web/routers/account_events.py` accepts signed account events and
  records processed event IDs so delivery is idempotent. `account.disabled`
  is recorded only. `account.deleted` removes a NUmer-only account and its
  identity, private data and unpublished submissions. Previously published
  events keep their organizer and move to the “Removed user” row. A linked
  Telegram or password account keeps its data and loses only the NUmer
  identity. See the [deletion rules](backend/SUPERAPP_BRIDGE.md#account-deletion).

## Verification

Run the checks in `.github/workflows/ci.yml` before reporting. The backend
coverage floor is 30%. The jobs also check real PostgreSQL integration,
Mini App and Flutter tests, migration safety and the production image. The
Android release build runs when the workflow detects Flutter changes.
Use `flutter_test` with hand-written fakes and mirror the source tree for new
Flutter tests.

## General

- Write all code, comments, documentation and commit messages in English.
- Keep changes minimal — only touch what the task requires.
- Do not add features, abstractions, or error handling that was not asked for.
- Do not create new files unless editing an existing one is not possible.
- Do not leave debug prints, temporary variables, commented-out code or emoji.
- Where this file is silent, apply the relevant rows of NUmer's DECISIONS.md
  section F. This repository keeps its existing layering and CI checks.
- Keep one source of truth for each subject. Update affected documentation in
  the same commit.
- Keep secrets out of code and Dart defines. The owner runs any server work.

## Comments

Write comments only when the **why** is non-obvious — a hidden constraint, a workaround, or something that would genuinely surprise a reader.

Rules:

- All comments lowercase, no period or punctuation at the end.
- One line maximum — no multi-line comment blocks.
- Do not explain what the code does, only why it exists if that is not clear.
- Fix existing comments only in files already touched by the task.

```python
# bad
# this function fetches the user from the database

# good
# aiogram does not pass a session in webhook context, so we open one here
```

## Code Style

- Follow existing patterns in the file you are editing.
- This is a fully async codebase — use async/await throughout (aiogram, SQLAlchemy async, FastAPI).
- Do not use bare `except:` — catch specific exceptions.
- Do not shadow builtins such as `type`, `id`, or `list`.
- Prefer early returns over deep nesting.
- Keep functions small — one responsibility per function.

## Naming

- `snake_case` for all Python identifiers.
- Short but descriptive — `get_user_events`, not `fetch` or `get_all_user_events_from_the_database`.
- Handler files should mirror what they handle. Use NUmer's Dart file naming
  rules for the Flutter package.

## Database

- Always use async sessions — never call synchronous SQLAlchemy in handlers or services.
- Pass sessions as function arguments — do not create them inside service functions.
- Use SQLAlchemy models from `backend/app/models/` — do not write raw SQL.
- Run `alembic -c backend/alembic.ini upgrade head` after adding or changing models.

## Handlers

- Handlers in `backend/app/handlers/` should be thin — delegate logic to `backend/app/services/`.
- Do not query the database directly in handlers.
- Use `backend/app/localization.py` or consistent inline strings for bot text.
  Keep Flutter ARB strings in `flutter_events/lib/l10n/arb/` in English,
  Russian and Kazakh, with matching keys and NUmer's copy rules.

## API

- All routes belong under `backend/app/web/routers/`.
- Validate all input with Pydantic schemas from `backend/app/web/schemas.py`.
- Return consistent JSON response shapes — do not vary the structure between endpoints.
- Use the auth dependency appropriate to the surface. Mini App routes use
  `backend/app/web/auth.py`, Flutter routes use `backend/app/web/flutter_auth.py`,
  and account events verify the delivery signature.

## Commits

- Use a conventional prefix (`feat`, `fix`, `refactor`, `docs`, `chore`, `test`)
  and a lowercase imperative subject with no trailing period.
- No issue or ticket numbers unless asked.
- Use a subject line only, with no trailers.

## What Not To Do

- Do not refactor code unrelated to the current task.
- Do not add logging unless asked.
- Do not write docstrings — type hints and good names are sufficient.
- Do not touch migrations unless a model actually changed.
- Do not hardcode values that belong in `backend/app/config.py`.
