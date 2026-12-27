#!/bin/bash
# ci separately runs database integration, container builds and conditional android release builds
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== Backend =="
(
    cd backend
    export PYTHONPATH=.
    export BOT_TOKEN=123456:test-token
    export SESSION_SECRET=test-session-secret
    uv sync --frozen --extra dev --no-install-project
    .venv/bin/python -m compileall -q app ../scripts ../tests/backend ../tests/integration
    .venv/bin/ruff check app ../scripts ../tests/backend ../tests/integration --select E9,F63,F7,F82
    .venv/bin/ruff format --check --diff app ../scripts ../tests/backend ../tests/integration
    .venv/bin/mypy app/web/auth.py app/services/accounts/security.py app/services/accounts/telegram_links.py app/services/accounts/telegram_account_links.py --ignore-missing-imports --check-untyped-defs
    .venv/bin/bandit -q -r app -x ../tests/backend --skip B104,B105,B110
    .venv/bin/pytest ../tests/backend --cov=app --cov-report=term-missing:skip-covered --cov-fail-under=30 -q
)

echo "== Deployment scripts =="
sh -n deploy/backup.sh
bash scripts/check-migrations.sh backend/alembic/versions

echo "== Mini App =="
(
    cd frontend
    npm ci
    npm test
)

echo "== Flutter =="
(
    cd flutter_events
    flutter pub get
    dart format --output=none --set-exit-if-changed lib test
    flutter analyze --no-pub
    flutter test --no-pub --reporter expanded
)

echo "Verification passed."
