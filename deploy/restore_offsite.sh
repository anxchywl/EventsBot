#!/bin/sh
set -eu
umask 077

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

usage='usage: restore_offsite.sh prepare|export|install /absolute/workspace'
[ "$#" -eq 2 ] || fail "$usage"
action=$1
work=$2
case "$action" in
    prepare|export|install) ;;
    *) fail "$usage" ;;
esac
case "$work" in
    /*) ;;
    *) fail 'use an absolute recovery workspace path' ;;
esac

repo=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
env_file=${ENV_FILE:-$repo/.env}
project=${COMPOSE_PROJECT_NAME:-events_bot}
compose_file=${COMPOSE_FILE:-$repo/docker/docker-compose.prod.yml}
candidate=events_restore_candidate
previous=events_restore_previous

compose() {
    docker compose --env-file "$env_file" -p "$project" -f "$compose_file" "$@"
}

postgres() {
    # shellcheck disable=SC2016
    compose exec -T postgres sh -ec '
        export PGPASSWORD="$POSTGRES_PASSWORD"
        tool=$1
        shift
        exec "$tool" -U "$POSTGRES_USER" "$@"
    ' postgres "$@"
}

live_database() {
    # shellcheck disable=SC2016
    compose exec -T postgres sh -ec 'printf "%s\n" "$POSTGRES_DB"'
}

stop_writers() {
    compose stop events-web bot backup
}

decrypt_dump() {
    : "${BACKUP_AGE_IDENTITY_FILE:?set BACKUP_AGE_IDENTITY_FILE}"
    [ -r "$BACKUP_AGE_IDENTITY_FILE" ] || fail 'the age identity file must be readable'
    age --decrypt --identity "$BACKUP_AGE_IDENTITY_FILE" \
        --output "$scratch/backup.dump" "$1"
    postgres pg_restore --list < "$scratch/backup.dump" >/dev/null
}

shell_quote() {
    printf "'"
    printf '%s' "$1" | sed "s/'/'\\\\''/g"
    printf "'"
}

if [ "$action" = prepare ] || [ "$action" = install ]; then
    [ -r "$env_file" ] || fail 'the production Compose environment file must be readable'
    ref_file=$(git -C "$repo" rev-parse --path-format=absolute --git-path "events-deployed-$project")
    [ -s "$ref_file" ] || fail 'the Events deployed ref is missing'
    ref=$(cat "$ref_file")
    EVENTS_IMAGE_REF=$(git -C "$repo" rev-parse --verify "$ref^{commit}")
    export EVENTS_IMAGE_REF
fi

if [ "$action" = prepare ]; then
    : "${BACKUP_OBJECT_KEY:?set BACKUP_OBJECT_KEY}"
    mkdir -m 700 "$work"
else
    [ -f "$work/backup.age" ] || fail 'prepare a verified recovery workspace first'
fi

scratch=$(mktemp -d "$work/.restore.XXXXXX")
trap 'rm -rf "$scratch"' 0
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

case "$action" in
    prepare)
        python3 "$repo/deploy/offsite_backup.py" download "$BACKUP_OBJECT_KEY" "$scratch/backup.age"
        decrypt_dump "$scratch/backup.age"
        rm -f "$scratch/backup.dump"
        live=$(live_database)
        case "$live" in
            ''|postgres|template0|template1|"$candidate"|"$previous")
                fail 'unexpected live database name'
                ;;
        esac
        stop_writers
        if [ "${EVENTS_SKIP_PRE_RESTORE:-0}" = 1 ]; then
            printf '[]\n' > "$scratch/pre-restore-deletions.json"
        else
            postgres pg_dump --dbname="$live" -Fc > "$scratch/pre-restore.dump"
            postgres pg_restore --list < "$scratch/pre-restore.dump" >/dev/null
            postgres psql -XAt --dbname="$live" --set=ON_ERROR_STOP=1 \
                > "$scratch/pre-restore-deletions.json" <<'SQL'
SELECT coalesce(json_agg(id ORDER BY id), '[]'::json)
FROM processed_account_events WHERE starts_with(id, 'deleted_');
SQL
            mv "$scratch/pre-restore.dump" "$work/pre-restore.dump"
        fi
        printf '%s\n' "$EVENTS_IMAGE_REF" > "$work/deployed-ref"
        printf '%s\n' "$live" > "$work/live-db"
        mv "$scratch/pre-restore-deletions.json" "$work/pre-restore-deletions.json"
        mv "$scratch/backup.age" "$work/backup.age"
        ;;
    export)
        : "${NUMER_FUNCTIONS_DIR:?set NUMER_FUNCTIONS_DIR}"
        : "${GCLOUD_PROJECT:?set GCLOUD_PROJECT}"
        export GCLOUD_PROJECT
        (
            cd "$NUMER_FUNCTIONS_DIR"
            node > "$scratch/numer-deletions.json" <<'JS'
const admin = require('firebase-admin');

async function exportDeletions() {
  const projectId = process.env.GCLOUD_PROJECT;
  const issuer = 'https://securetoken.google.com/' + projectId;
  admin.initializeApp({ projectId });
  const events = await admin.firestore().collection('accountEvents')
    .where('type', '==', 'account.deleted').get();
  const ids = events.docs.filter(event => event.get('issuer') === issuer).map(event => {
    if (typeof event.get('subject') !== 'string' || event.id !== 'deleted_' + event.get('subject')) {
      throw new Error('invalid deletion event');
    }
    return event.id;
  });
  process.stdout.write(JSON.stringify({ issuer, ids }));
}

exportDeletions().catch(() => {
  console.error('Events deletion export failed');
  process.exitCode = 1;
});
JS
        )
        python3 - "$scratch/numer-deletions.json" "$work/pre-restore-deletions.json" \
            > "$scratch/deletions.json" <<'PY'
import json
import sys
from pathlib import Path

ledger = json.loads(Path(sys.argv[1]).read_text())
live_ids = json.loads(Path(sys.argv[2]).read_text())
if not isinstance(live_ids, list) or not isinstance(ledger["ids"], list):
    raise SystemExit("invalid deletion export")
ledger["ids"] = sorted(set(ledger["ids"] + live_ids))
json.dump(ledger, sys.stdout)
PY
        mv "$scratch/deletions.json" "$work/deletions.json"
        ;;
    install)
        [ -f "$work/deletions.json" ] || fail 'export and review deletion IDs before installing'
        [ "$(cat "$work/deployed-ref")" = "$EVENTS_IMAGE_REF" ] ||
            fail 'the deployed ref changed since prepare'
        live=$(live_database)
        [ "$(cat "$work/live-db")" = "$live" ] ||
            fail 'the live database name changed since prepare'
        decrypt_dump "$work/backup.age"

        stop_writers
        postgres psql -X --dbname=postgres --set=ON_ERROR_STOP=1 --set=candidate="$candidate" <<'SQL'
CREATE DATABASE :"candidate" TEMPLATE template0;
SQL
        postgres pg_restore --dbname="$candidate" --no-owner --exit-on-error --single-transaction \
            < "$scratch/backup.dump"
        compose run --rm --no-deps -T --pull never events-web \
            python -m app.services.accounts.restore_account_deletions "$candidate" < "$work/deletions.json"

        postgres psql -X --dbname=postgres --set=ON_ERROR_STOP=1 --single-transaction --file=- \
            --set=live="$live" --set=candidate="$candidate" --set=previous="$previous" <<'SQL'
ALTER DATABASE :"live" RENAME TO :"previous";
ALTER DATABASE :"candidate" RENAME TO :"live";
SQL
        printf '%s\n' 'Database swapped. After offline verification, restart Events services:'
        printf 'EVENTS_IMAGE_REF=%s docker compose --env-file %s -p %s -f %s up -d --no-deps --no-build --pull never events-web bot backup\n' \
            "$(shell_quote "$EVENTS_IMAGE_REF")" "$(shell_quote "$env_file")" \
            "$(shell_quote "$project")" "$(shell_quote "$compose_file")"
        ;;
esac
