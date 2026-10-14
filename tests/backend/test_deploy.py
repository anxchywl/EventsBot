import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


DEPLOY_DIR = Path(__file__).resolve().parents[2] / "deploy"


def test_production_backup_has_offsite_tools_and_environment():
    repo = DEPLOY_DIR.parent
    compose = yaml.safe_load((repo / "docker/docker-compose.prod.yml").read_text())
    backup = compose["services"]["backup"]
    build = backup["build"]
    dockerfile = repo / "docker" / build["context"] / build["dockerfile"]
    assert "RUN apk add --no-cache age aws-cli" in dockerfile.read_text()
    for setting in (
        "BACKUP_AGE_RECIPIENT",
        "BACKUP_S3_ENDPOINT",
        "BACKUP_S3_REGION",
        "BACKUP_S3_BUCKET",
        "BACKUP_S3_ACCESS_KEY_ID",
        "BACKUP_S3_SECRET_ACCESS_KEY",
    ):
        assert backup["environment"][setting] == "${" + setting + ":-}"
    retention_env = backup["environment"]["BACKUP_REMOTE_RETENTION_DAYS"]
    assert retention_env == "${BACKUP_REMOTE_RETENTION_DAYS:-30}"


@pytest.fixture
def release(tmp_path):
    shutil.copytree(DEPLOY_DIR, tmp_path / "deploy")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/check-migrations.sh").write_text("exit 0\n")
    (tmp_path / "compose.yml").touch()
    (tmp_path / "test.env").touch()
    healthcheck_tmp = tmp_path / "tmp"
    healthcheck_tmp.mkdir()
    for name, script in {
        "git": """\
case "$*" in
    'rev-parse HEAD') echo candidate ;;
    'rev-parse --git-path '*) echo deployed-ref ;;
    'rev-parse --verify '*) printf '%s\\n' "${3%\\^\\{commit\\}}" ;;
    'rev-parse HEAD~1') echo wrong-parent ;;
    'checkout --quiet '*)
        echo "checkout $3" >> calls
        printf 'exit 1\\n' > deploy/deploy-healthcheck.sh
        ;;
    *) exit 2 ;;
esac
""",
        "docker": """\
echo "$*" >> calls
case "$*" in
    *' run --rm -T backup once') exit "${BACKUP_EXIT:-0}" ;;
    *' alembic -c backend/alembic.ini upgrade head') exit 0 ;;
    *' alembic -c backend/alembic.ini current --check-heads') exit "${HEADS_EXIT:-0}" ;;
    *' ps -q '*) echo container ;;
    'inspect '*) echo healthy ;;
    *' exec -T postgres pg_isready '*) cat >/dev/null ;;
    *' redis sh -c '*) echo PONG ;;
    *' events-web python -') cat >/dev/null ;;
    *' logs --since 2m events-web bot') printf '%s\\n' "${STARTUP_LOG:-}" ;;
esac
""",
    }.items():
        fake = tmp_path / name
        fake.write_text("#!/bin/bash\n" + script)
        fake.chmod(0o755)

    def deploy(**overrides):
        env = {
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "TMPDIR": str(healthcheck_tmp),
            "COMPOSE_FILE": "compose.yml",
            "COMPOSE_PROJECT_NAME": "events-test",
            "ENV_FILE": "test.env",
            "DEPLOY_PREVIOUS_REF": "bootstrap",
            "ROLLBACK_ENABLED": "true",
            **overrides,
        }
        result = subprocess.run(
            ["bash", "deploy/deploy.sh"],
            cwd=tmp_path,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        assert not list(healthcheck_tmp.iterdir())
        return result, (tmp_path / "calls").read_text()

    return deploy, tmp_path / "deployed-ref"


def test_deploy_backs_up_before_migration_and_records_healthy_ref(release):
    deploy, deployed_ref = release
    result, calls = deploy()

    assert result.returncode == 0, result.stdout + result.stderr
    assert calls.index(" run --rm -T backup once") < calls.index(" upgrade head")
    assert deployed_ref.read_text().strip() == "candidate"


def test_failed_backup_stops_deploy_before_migration(release):
    deploy, deployed_ref = release
    deployed_ref.write_text("known-good\n")
    result, calls = deploy(BACKUP_EXIT="1")

    assert result.returncode != 0
    assert " upgrade head" not in calls
    assert "checkout " not in calls
    assert deployed_ref.read_text().strip() == "known-good"


def test_failed_first_upgrade_keeps_the_bootstrap_ref(release):
    deploy, deployed_ref = release
    result, _ = deploy(BACKUP_EXIT="1")

    assert result.returncode != 0
    assert deployed_ref.read_text().strip() == "bootstrap"


def test_failed_head_check_rolls_back_to_last_healthy_ref(release):
    deploy, deployed_ref = release
    deployed_ref.write_text("known-good\n")
    result, calls = deploy(HEADS_EXIT="1")

    assert result.returncode != 0
    _, rollback_calls = calls.split("checkout known-good\n", 1)
    assert " exec -T postgres pg_isready " in rollback_calls
    assert " exec -T redis sh -c " in rollback_calls
    assert " exec -T events-web python -" in rollback_calls
    assert " logs --since 2m events-web bot" in rollback_calls
    assert calls.count(" current --check-heads") == 1
    assert "Health verification passed." in result.stdout
    assert "Deployment rolled back to known-good" in result.stderr
    assert deployed_ref.read_text().strip() == "known-good"


def test_rollback_rejects_critical_startup_logs(release):
    deploy, deployed_ref = release
    deployed_ref.write_text("known-good\n")
    result, _ = deploy(HEADS_EXIT="1", STARTUP_LOG="Application startup failed")

    assert result.returncode != 0
    assert "startup logs contain critical errors" in result.stderr
    assert "Deployment rolled back" not in result.stderr


def test_without_a_deployed_ref_rollback_does_not_guess(release):
    deploy, deployed_ref = release
    result, calls = deploy(DEPLOY_PREVIOUS_REF="", HEADS_EXIT="1")

    assert result.returncode != 0
    assert "checkout " not in calls
    assert not deployed_ref.exists()


def test_predeploy_dump_does_not_overwrite_scheduled_dump(tmp_path):
    for name, script in {
        "date": "echo 20261130-123456",
        "pg_dump": 'while [ "$1" != "-f" ]; do shift; done\nprintf dump > "$2"',
        "pg_restore": 'test -s "$2"',
    }.items():
        fake = tmp_path / name
        fake.write_text("#!/bin/sh\n" + script + "\n")
        fake.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "BACKUP_DIR": str(tmp_path),
        "POSTGRES_HOST": "database",
        "POSTGRES_USER": "test",
        "POSTGRES_DB": "test",
    }
    for _ in range(2):
        subprocess.run(
            ["sh", str(DEPLOY_DIR / "backup.sh"), "once"],
            env=env,
            check=True,
            capture_output=True,
        )

    dumps = list(tmp_path.glob("events_bot-*.dump"))
    assert len(dumps) == 2
    assert all(dump.stat().st_mode & 0o777 == 0o600 for dump in dumps)


@pytest.fixture
def offsite_backup(tmp_path):
    backups = tmp_path / "backups"
    scratch = tmp_path / "scratch"
    backups.mkdir()
    scratch.mkdir()
    for name, script in {
        "pg_dump": 'while [ "$1" != "-f" ]; do shift; done\nprintf dump > "$2"',
        "pg_restore": 'test -s "$2" && [ "${FAIL_STAGE:-}" != dump ]',
        "date": """\
[ "$1" != "+%s" ] || { echo 1796040000; exit; }
if [ "${2:-}" = "-d" ] && [ "$(uname -s)" = Darwin ]; then
    exec /bin/date -u -r "${3#@}" "$4"
fi
exec /bin/date "$@"
""",
        "age": """\
echo age >> "$TEST_DIR/calls"
[ "$1 $2 $3" = "--recipient <recipient> --output" ] || exit 2
[ "${FAIL_STAGE:-}" != age ] || { echo "$TEST_PRIVATE_DETAIL" >&2; exit 1; }
printf 'encrypted:' > "$4"
cat "$5" >> "$4"
""",
        "aws": """\
[ "$1 $2 $3 $4" = "--endpoint-url <endpoint> --region <region>" ] || exit 2
[ "$AWS_ACCESS_KEY_ID $AWS_SECRET_ACCESS_KEY" = "<access-key> <secret-key>" ] || exit 2
shift 4
operation=$2
echo "$operation" >> "$TEST_DIR/calls"
[ "${FAIL_STAGE:-}" != "$operation" ] || {
    echo "$TEST_PRIVATE_DETAIL" >&2
    exit 1
}
case "$1 $2" in
    's3 cp')
        case "$4" in "s3://<bucket>/database/events_bot-"*.dump.age) ;; *) exit 2 ;; esac
        test "$5" = --metadata || exit 2
        basename "$4" > "$TEST_DIR/uploaded-name"
        cp "$3" "$TEST_DIR/object"
        printf '%s' "${6#sha256=}" > "$TEST_DIR/checksum"
        ;;
    's3api get-object')
        [ "$3 $4 $5 $6" = "--bucket <bucket> --key database/$(cat "$TEST_DIR/uploaded-name")" ] || exit 2
        [ "$7 $8 $9 ${10}" = '--query [ContentLength, Metadata.sha256] --output text' ] || exit 2
        cp "$TEST_DIR/object" "${11}"
        size=$(wc -c < "$TEST_DIR/object")
        checksum=$(cat "$TEST_DIR/checksum")
        case "${FAIL_STAGE:-}" in
            size) size=$((size - 1)) ;;
            metadata) checksum=wrong ;;
            corrupt) printf 'encrypted:bad!' > "${11}" ;;
        esac
        printf '%s\t%s\n' "$((size))" "$checksum"
        ;;
    's3api list-objects-v2')
        [ "$3 $4 $5 $6" = "--bucket <bucket> --prefix database/events_bot-" ] || exit 2
        printf '%s' "$8" > "$TEST_DIR/filter"
        printf '%s\n' 'database/events_bot-20260101-000000-a1b2c3.dump.age' \
            'database/events_bot-20260101-000000-not-a-backup.dump.age'
        printf 'database/%s\n' "$(cat "$TEST_DIR/uploaded-name")"
        ;;
    's3api delete-object')
        [ "$3 $4 $5" = "--bucket <bucket> --key" ] || exit 2
        printf '%s\n' "$6" >> "$TEST_DIR/deleted"
        ;;
    *) exit 2 ;;
esac
""",
    }.items():
        fake = tmp_path / name
        fake.write_text("#!/bin/sh\n" + script + "\n")
        fake.chmod(0o755)

    def backup(**overrides):
        return subprocess.run(
            ["sh", str(DEPLOY_DIR / "backup.sh"), "once"],
            env={
                **os.environ,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "BACKUP_DIR": str(backups),
                "BACKUP_RETENTION_DAYS": "14",
                "BACKUP_REMOTE_RETENTION_DAYS": "",
                "TMPDIR": str(scratch),
                "POSTGRES_HOST": "database",
                "POSTGRES_USER": "test",
                "POSTGRES_DB": "test",
                "BACKUP_AGE_RECIPIENT": "<recipient>",
                "BACKUP_S3_ENDPOINT": "<endpoint>",
                "BACKUP_S3_REGION": "<region>",
                "BACKUP_S3_BUCKET": "<bucket>",
                "BACKUP_S3_ACCESS_KEY_ID": "<access-key>",
                "BACKUP_S3_SECRET_ACCESS_KEY": "<secret-key>",
                "TEST_DIR": str(tmp_path),
                "TEST_PRIVATE_DETAIL": "<private storage detail>",
                "FAIL_STAGE": "",
                **overrides,
            },
            capture_output=True,
            text=True,
        )

    return backup, backups, scratch


@pytest.mark.parametrize(
    ("retention", "cutoff"),
    [("", "2026-10-31T12:00:00"), ("7", "2026-11-23T12:00:00")],
)
def test_backup_encrypts_verifies_and_rotates_offsite(
    offsite_backup, tmp_path, retention, cutoff
):
    backup, backups, scratch = offsite_backup
    result = backup(BACKUP_REMOTE_RETENTION_DAYS=retention)

    assert result.returncode == 0
    assert "backup off-site verified" in result.stdout
    (dump,) = backups.glob("events_bot-*.dump")
    assert dump.read_bytes() == b"dump"
    assert (tmp_path / "uploaded-name").read_text().strip() == dump.name + ".age"
    ciphertext = (tmp_path / "object").read_bytes()
    assert ciphertext == b"encrypted:dump"
    assert (tmp_path / "checksum").read_text() == hashlib.sha256(ciphertext).hexdigest()
    assert (tmp_path / "calls").read_text().splitlines() == [
        "age",
        "cp",
        "get-object",
        "list-objects-v2",
        "delete-object",
    ]
    retention_filter = (tmp_path / "filter").read_text()
    assert retention_filter == f"Contents[?LastModified < '{cutoff}'].[Key]"
    deleted = (tmp_path / "deleted").read_text().splitlines()
    assert deleted == ["database/events_bot-20260101-000000-a1b2c3.dump.age"]
    assert not list(scratch.iterdir())
    assert (backups / "offsite" / "verified").is_file()


@pytest.mark.parametrize(
    ("stage", "message"),
    [
        ("missing", "configuration incomplete"),
        ("retention", "invalid BACKUP_REMOTE_RETENTION_DAYS"),
        ("age", "encryption failed"),
        ("cp", "upload failed"),
        ("get-object", "download failed"),
        ("size", "size or checksum mismatch"),
        ("metadata", "size or checksum mismatch"),
        ("corrupt", "size or checksum mismatch"),
        ("list-objects-v2", "retention failed"),
        ("delete-object", "retention failed"),
    ],
)
def test_offsite_failure_preserves_local_rotation_and_reports_failure(
    offsite_backup, tmp_path, stage, message
):
    backup, backups, scratch = offsite_backup
    old = backups / "events_bot-old.dump"
    old.write_bytes(b"old")
    os.utime(old, (0, 0))
    overrides = {"FAIL_STAGE": stage}
    if stage == "missing":
        overrides["BACKUP_S3_ENDPOINT"] = ""
    if stage == "retention":
        overrides["BACKUP_REMOTE_RETENTION_DAYS"] = "0"

    result = backup(**overrides)

    assert result.returncode == 0
    assert "ERROR off-site backup" in result.stderr
    assert message in result.stderr
    assert "backup off-site verified" not in result.stdout
    assert "<private storage detail>" not in result.stdout + result.stderr
    assert not old.exists()
    assert len(list(backups.iterdir())) == 1
    assert not list(scratch.iterdir())
    assert not (tmp_path / "deleted").exists()
    if stage in {"missing", "retention"}:
        assert not (tmp_path / "calls").exists()


def test_invalid_local_dump_never_reaches_offsite_storage(offsite_backup, tmp_path):
    backup, backups, scratch = offsite_backup
    old = backups / "events_bot-old.dump"
    old.write_bytes(b"old")
    os.utime(old, (0, 0))
    result = backup(FAIL_STAGE="dump")

    assert result.returncode != 0
    assert list(backups.iterdir()) == [old]
    assert not list(scratch.iterdir())
    assert not (tmp_path / "calls").exists()


def test_offsite_failure_does_not_refresh_monitor_marker(offsite_backup):
    backup, backups, _ = offsite_backup
    assert backup().returncode == 0
    marker = backups / "offsite" / "verified"
    os.utime(marker, (123, 123))

    result = backup(FAIL_STAGE="get-object")

    assert result.returncode == 0
    assert "ERROR off-site backup" in result.stderr
    assert marker.stat().st_mtime == 123
