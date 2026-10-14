#!/bin/sh
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
script_dir=$(CDPATH='' cd "$(dirname "$0")" && pwd)

log() { echo "$(date -Iseconds) $*"; }

run_once() {
    ts=$(date -u +%Y%m%d-%H%M%S) || return 1
    tmp=$(mktemp "$BACKUP_DIR/events_bot-$ts.partial.XXXXXX") || return 1
    out="$BACKUP_DIR/events_bot-$ts-${tmp##*.}.dump"

    # a crashed dump must never look like a restorable backup
    if ! pg_dump -h "$POSTGRES_HOST" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$tmp" >/dev/null; then
        log "ERROR pg_dump failed"
        rm -f "$tmp"
        return 1
    fi

    if ! pg_restore --list "$tmp" >/dev/null 2>&1; then
        log "ERROR dump failed verification, discarding"
        rm -f "$tmp"
        return 1
    fi

    mv "$tmp" "$out" || return 1
    log "backup ok: $(basename "$out") ($(du -h "$out" | cut -f1))"

    # a failing dump must not age out the last good one
    find "$BACKUP_DIR" -maxdepth 1 -name 'events_bot-*.dump' -mtime "+$RETENTION_DAYS" -print -delete 2>/dev/null |
        while read -r old; do log "pruned $(basename "$old")"; done

    find "$BACKUP_DIR" -maxdepth 1 -name '*.partial*' -mmin +120 -delete 2>/dev/null || true
    python3 "$script_dir/offsite_backup.py" backup "$out" "$BACKUP_DIR/offsite/verified" || :
}

if [ "${1:-}" = "once" ]; then
    run_once
    exit $?
fi

# cron drops the database and storage environment from scheduled jobs
log "backup loop started (interval ${INTERVAL}s, retention ${RETENTION_DAYS}d)"
while true; do
    run_once || log "backup cycle failed; retrying next interval"
    sleep "$INTERVAL"
done
