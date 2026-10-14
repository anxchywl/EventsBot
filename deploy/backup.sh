#!/bin/sh
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
REMOTE_RETENTION_DAYS="${BACKUP_REMOTE_RETENTION_DAYS:-30}"

log() { echo "$(date -Iseconds) $*"; }

fail_offsite() {
    log "ERROR off-site backup: $*" >&2
    exit 1
}

s3() {
    AWS_ACCESS_KEY_ID="$BACKUP_S3_ACCESS_KEY_ID" \
    AWS_SECRET_ACCESS_KEY="$BACKUP_S3_SECRET_ACCESS_KEY" \
    AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null \
    AWS_EC2_METADATA_DISABLED=true AWS_PAGER='' \
    AWS_REQUEST_CHECKSUM_CALCULATION=when_required AWS_RESPONSE_CHECKSUM_VALIDATION=when_required \
        aws --endpoint-url "$BACKUP_S3_ENDPOINT" --region "$BACKUP_S3_REGION" "$@" 2>/dev/null
}

prune_offsite() {
    current_key=$1
    now=$(date +%s) || return 1
    cutoff=$(date -u -d "@$((now - REMOTE_RETENTION_DAYS * 86400))" +%Y-%m-%dT%H:%M:%S) || return 1
    keys=$(s3 s3api list-objects-v2 --bucket "$BACKUP_S3_BUCKET" --prefix database/events_bot- \
        --query "Contents[?LastModified < '$cutoff'].[Key]" --output text) || return 1
    while IFS= read -r key; do
        [ "$key" != "$current_key" ] || continue
        printf '%s\n' "$key" | grep -Eq '^database/events_bot-[0-9]{8}-[0-9]{6}-[A-Za-z0-9]{6}\.dump\.age$' || continue
        s3 s3api delete-object --bucket "$BACKUP_S3_BUCKET" --key "$key" >/dev/null || return 1
    done <<EOF
$keys
EOF
}

copy_offsite() (
    if [ -z "${BACKUP_AGE_RECIPIENT:-}" ] || [ -z "${BACKUP_S3_ENDPOINT:-}" ] ||
       [ -z "${BACKUP_S3_REGION:-}" ] || [ -z "${BACKUP_S3_BUCKET:-}" ] ||
       [ -z "${BACKUP_S3_ACCESS_KEY_ID:-}" ] || [ -z "${BACKUP_S3_SECRET_ACCESS_KEY:-}" ]; then
        fail_offsite "configuration incomplete"
    fi
    case "$REMOTE_RETENTION_DAYS" in
        0*|*[!0-9]*|?????*) fail_offsite "invalid BACKUP_REMOTE_RETENTION_DAYS" ;;
    esac

    umask 077
    scratch=$(mktemp -d "${TMPDIR:-/tmp}/events-offsite.XXXXXX" 2>/dev/null) ||
        fail_offsite "cannot create scratch directory"
    trap 'rm -rf -- "$scratch"' EXIT
    trap 'exit 1' HUP INT TERM
    encrypted=$scratch/backup.age
    key="database/${1##*/}.age"

    age --recipient "$BACKUP_AGE_RECIPIENT" --output "$encrypted" "$1" >/dev/null 2>&1 ||
        fail_offsite "encryption failed"
    if ! checksum=$(sha256sum < "$encrypted") || ! size=$(wc -c < "$encrypted"); then
        fail_offsite "cannot read encrypted dump"
    fi
    checksum=${checksum%% *}
    s3 s3 cp "$encrypted" "s3://$BACKUP_S3_BUCKET/$key" --metadata "sha256=$checksum" --only-show-errors >/dev/null ||
        fail_offsite "upload failed"

    # read back the stored bytes because multipart etags are not full object checksums
    rm -f "$encrypted" || fail_offsite "cannot clear scratch file"
    metadata=$(s3 s3api get-object --bucket "$BACKUP_S3_BUCKET" --key "$key" \
        --query '[ContentLength, Metadata.sha256]' --output text "$encrypted") ||
        fail_offsite "download failed"
    if ! stored_checksum=$(sha256sum < "$encrypted") || ! stored_size=$(wc -c < "$encrypted"); then
        fail_offsite "cannot read downloaded dump"
    fi
    if [ "$metadata" != "$(printf '%s\t%s' "$((size))" "$checksum")" ] ||
       [ "$stored_size" -ne "$size" ] || [ "${stored_checksum%% *}" != "$checksum" ]; then
        fail_offsite "size or checksum mismatch"
    fi

    prune_offsite "$key" || fail_offsite "retention failed"
    if ! { mkdir -p "$BACKUP_DIR/offsite" && touch "$BACKUP_DIR/offsite/verified"; } 2>/dev/null; then
        fail_offsite "cannot update monitor marker"
    fi
    log "backup off-site verified: ${1##*/}.age"
)

run_once() {
    ts=$(date -u +%Y%m%d-%H%M%S) || return 1
    tmp=$(mktemp "$BACKUP_DIR/events_bot-$ts.partial.XXXXXX") || return 1
    out="$BACKUP_DIR/events_bot-$ts-${tmp##*.}.dump"

    # a crashed dump must never look like a restorable backup
    if ! pg_dump -h "$POSTGRES_HOST" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$tmp" >/dev/null 2>&1; then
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
    copy_offsite "$out" || :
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
