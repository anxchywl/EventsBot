#!/bin/bash
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker/docker-compose.prod.yml}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-events_bot}"
ENV_FILE="${ENV_FILE:-.env}"
ROLLBACK_ENABLED="${ROLLBACK_ENABLED:-true}"

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
err() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] ERROR: $*" >&2; exit 1; }

for arg in "$@"; do
    case "$arg" in
        -v|--volumes) err "Refusing volume deletion flags" ;;
        --rmi) err "Refusing image removal flags" ;;
    esac
done

[ -f "${COMPOSE_FILE}" ] || err "Compose file not found: ${COMPOSE_FILE}"
[ -f "${ENV_FILE}" ] || err "Environment file not found: ${ENV_FILE}"

CURRENT_REF=$(git rev-parse HEAD)
export EVENTS_IMAGE_REF="$CURRENT_REF"
DEPLOYED_REF_FILE=$(git rev-parse --git-path "events-deployed-${COMPOSE_PROJECT_NAME}")
PREVIOUS_REF="${DEPLOY_PREVIOUS_REF:-}"
if [ -f "${DEPLOYED_REF_FILE}" ]; then
    PREVIOUS_REF=$(<"${DEPLOYED_REF_FILE}")
fi
if [ -n "${PREVIOUS_REF}" ]; then
    PREVIOUS_REF=$(git rev-parse --verify "${PREVIOUS_REF}^{commit}")
fi

COMPOSE_ARGS=(-p "${COMPOSE_PROJECT_NAME}" -f "${COMPOSE_FILE}")
COMPOSE_ARGS=(--env-file "${ENV_FILE}" "${COMPOSE_ARGS[@]}")

compose() {
    docker compose "${COMPOSE_ARGS[@]}" "$@"
}

# a stale ghcr.io login of another project on this host fails even anonymous
# pulls, so the build reads no shared registry credentials
build_images() {
    build_config=$(mktemp -d)
    if ! DOCKER_CONFIG="${build_config}" compose build; then
        rm -rf -- "${build_config}"
        return 1
    fi
    rm -rf -- "${build_config}"
}

record_deployed_ref() {
    local pending_ref
    pending_ref=$(mktemp "${DEPLOYED_REF_FILE}.XXXXXX")
    printf '%s\n' "$1" > "${pending_ref}"
    mv -f "${pending_ref}" "${DEPLOYED_REF_FILE}"
}

prune_release_images() {
    # a same-ref redeploy cannot identify the previous distinct release
    if [ -z "${PREVIOUS_REF}" ] || [ "${PREVIOUS_REF}" = "${CURRENT_REF}" ]; then
        return 0
    fi

    local tags tag recorded
    # other compose projects on this host record their releases beside ours
    recorded=$(cat "$(dirname "${DEPLOYED_REF_FILE}")"/events-deployed-* 2>/dev/null || true)
    if ! tags=$(docker image ls events-bot-web --format '{{.Tag}}'); then
        log "WARNING: Could not list old Events web images" >&2
        return 0
    fi
    while IFS= read -r tag; do
        if [[ "${tag}" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] &&
            [ "${tag}" != "${CURRENT_REF}" ] && [ "${tag}" != "${PREVIOUS_REF}" ] &&
            ! grep -qxF "${tag}" <<< "${recorded}"; then
            if ! docker image rm --no-prune "events-bot-web:${tag}"; then
                log "WARNING: Could not remove old Events web image ${tag}" >&2
            fi
        fi
    done <<< "${tags}"
}

if [ ! -f "${DEPLOYED_REF_FILE}" ] && [ -n "${PREVIOUS_REF}" ] && [ "${PREVIOUS_REF}" != "${CURRENT_REF}" ]; then
    record_deployed_ref "${PREVIOUS_REF}"
fi

rollback() {
    local exit_code="$1"
    local line_no="$2"
    trap - ERR
    log "Deployment failed at line ${line_no} with exit code ${exit_code}"
    if [ "${ROLLBACK_ENABLED}" != "true" ]; then
        err "Rollback is disabled"
    fi
    if [ -z "${PREVIOUS_REF}" ] || [ "${PREVIOUS_REF}" = "${CURRENT_REF}" ]; then
        err "Rollback skipped because no different deployed ref is available"
    fi

    # not local, linux drops a local before the exit trap reads it
    healthcheck=$(mktemp)
    trap 'rm -f -- "${healthcheck}"' EXIT
    cp deploy/deploy-healthcheck.sh "${healthcheck}"
    log "Rolling back to ${PREVIOUS_REF}..."
    git checkout --quiet "${PREVIOUS_REF}"
    export EVENTS_IMAGE_REF="$PREVIOUS_REF"
    build_images
    compose up -d --remove-orphans
    bash "${healthcheck}" --skip-alembic </dev/null
    record_deployed_ref "${PREVIOUS_REF}"
    err "Deployment rolled back to ${PREVIOUS_REF}; database migrations were not downgraded"
}

log "Deploying Events Bot ${CURRENT_REF} with ${COMPOSE_FILE}"

log "Checking migration safety..."
bash scripts/check-migrations.sh backend/alembic/versions

log "Validating Compose configuration..."
compose config --quiet

log "Pulling base images..."
compose pull --ignore-buildable --quiet 2>/dev/null || true

log "Building application images..."
build_images

log "Backing up PostgreSQL before migrations..."
compose run --rm -T backup once

trap 'rollback "$?" "$LINENO"' ERR

log "Running database migrations..."
compose run --rm events-web alembic -c backend/alembic.ini upgrade head

log "Starting services..."
compose up -d --remove-orphans

log "Running health verification..."
bash deploy/deploy-healthcheck.sh

record_deployed_ref "${CURRENT_REF}"
trap - ERR
prune_release_images
log "Deployment complete."
compose ps
