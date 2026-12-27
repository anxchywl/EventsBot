import asyncio
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
import yaml


DEPLOY_DIR = Path(__file__).resolve().parents[3] / "deploy"


def test_production_backup_has_offsite_tools_and_environment():
    repo = DEPLOY_DIR.parent
    compose = yaml.safe_load((repo / "docker/docker-compose.prod.yml").read_text())
    assert (
        compose["services"]["events-web"]["image"]
        == "events-bot-web:${EVENTS_IMAGE_REF:-local}"
    )
    backup = compose["services"]["backup"]
    build = backup["build"]
    dockerfile = repo / "docker" / build["context"] / build["dockerfile"]
    assert "RUN apk add --no-cache age aws-cli python3" in dockerfile.read_text()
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
    assert backup["environment"]["BACKUP_REMOTE_KEEP"] == "${BACKUP_REMOTE_KEEP:-7}"
    assert backup["mem_limit"] == "256m"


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
    'rev-parse HEAD') echo "${TEST_CURRENT_REF:-candidate}" ;;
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
    *' build') echo "build ref $EVENTS_IMAGE_REF" >> calls ;;
    *' run --rm -T backup once') exit "${BACKUP_EXIT:-0}" ;;
    *' alembic -c backend/alembic.ini upgrade head') exit 0 ;;
    *' alembic -c backend/alembic.ini current --check-heads') exit "${HEADS_EXIT:-0}" ;;
    *' ps -q '*) echo container ;;
    'inspect '*) echo healthy ;;
    *' exec -T postgres pg_isready '*) cat >/dev/null ;;
    *' redis sh -c '*) echo PONG ;;
    *' events-web python -') cat >/dev/null ;;
    *' logs --since 2m events-web bot') printf '%s\\n' "${STARTUP_LOG:-}" ;;
    'image ls events-bot-web '*) printf '%s\\n' "${TEST_IMAGE_TAGS:-}" ;;
    'image rm --no-prune '*) exit "${IMAGE_RM_EXIT:-0}" ;;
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
    assert "build ref candidate" in calls
    assert deployed_ref.read_text().strip() == "candidate"


@pytest.mark.parametrize("remove_exit", ["0", "1"])
def test_deploy_prunes_only_old_commit_tags_after_healthcheck(release, remove_exit):
    deploy, deployed_ref = release
    oldest, previous, current = (digit * 40 for digit in "abc")
    deployed_ref.write_text(f"{previous}\n")
    env = {
        "TEST_CURRENT_REF": current,
        "TEST_IMAGE_TAGS": "\n".join((oldest, previous, current, "local", "<none>")),
        "IMAGE_RM_EXIT": remove_exit,
    }

    result, calls = deploy(**env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert deployed_ref.read_text().strip() == current
    assert calls.index(" logs --since 2m events-web bot") < calls.index("image ls ")
    assert [line for line in calls.splitlines() if line.startswith("image rm ")] == [
        f"image rm --no-prune events-bot-web:{oldest}"
    ]
    assert ("Could not remove old Events web image" in result.stderr) == (
        remove_exit == "1"
    )

    result, redeploy_calls = deploy(**env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert redeploy_calls.count("image ls ") == 1


def test_deploy_keeps_images_recorded_by_other_projects(release):
    deploy, deployed_ref = release
    other, previous, current = (digit * 40 for digit in "def")
    deployed_ref.write_text(f"{previous}\n")
    (deployed_ref.parent / "events-deployed-staging").write_text(f"{other}\n")

    result, calls = deploy(
        TEST_CURRENT_REF=current,
        TEST_IMAGE_TAGS="\n".join((other, previous, current)),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "image rm " not in calls


def test_failed_backup_stops_deploy_before_migration(release):
    deploy, deployed_ref = release
    deployed_ref.write_text("known-good\n")
    result, calls = deploy(BACKUP_EXIT="1")

    assert result.returncode != 0
    assert " upgrade head" not in calls
    assert "checkout " not in calls
    assert "image ls " not in calls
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
    assert "build ref known-good" in rollback_calls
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


OLD_KEY = "database/events_bot-20260101-000000-a1b2c3.dump.age"
OTHER_KEY = "database/events_bot-20260101-000000-not-a-backup.dump.age"

FAKE_AWS = r"""
import json
import os
from pathlib import Path
import re
import sys

args = sys.argv[1:]
assert args[:4] == ["--endpoint-url", "<endpoint>", "--region", "<region>"]
assert os.environ["AWS_ACCESS_KEY_ID"] == "<access-key>"
assert os.environ["AWS_SECRET_ACCESS_KEY"] == "<secret-key>"
assert "AWS_SESSION_TOKEN" not in os.environ
root = Path(os.environ["TEST_DIR"])
objects = root / "objects"
failure = os.environ["FAIL_STAGE"]
service, operation = args[4:6]

def option(name):
    return args[args.index(name) + 1]

with (root / "calls").open("a") as log:
    print(operation, file=log)
if failure == operation:
    print("old diagnostic " * 50, file=sys.stderr)
    sys.exit("request rejected: " + os.environ["TEST_PRIVATE_DETAIL"])

if (service, operation) == ("s3", "cp"):
    key = args[7].removeprefix("s3://<bucket>/")
    (objects / key).write_bytes(Path(args[6]).read_bytes())
    (root / "uploaded-name").write_text(Path(key).name)
    (root / "checksum").write_text(option("--metadata").removeprefix("sha256="))
elif operation == "get-object":
    assert option("--bucket") == "<bucket>"
    content = (objects / option("--key")).read_bytes()
    Path(args[-1]).write_bytes(b"encrypted:bad!" if failure == "corrupt" else content)
    fields = {
        "ContentLength": len(content) - (failure == "size"),
        "Metadata.sha256": "wrong" if failure == "metadata" else (root / "checksum").read_text(),
        "LastModified": os.environ["TEST_LAST_MODIFIED"],
    }
    if "--query" in args:
        query = option("--query")
        assert query.startswith("[") and query.endswith("]")
        values = [fields[name] for name in query[1:-1].split(", ")]
        if option("--output") == "text":
            print(chr(9).join(map(str, values)))
        else:
            assert option("--output") == "json"
            print(json.dumps(values))
    else:
        print(json.dumps({"ContentLength": fields["ContentLength"],
                          "Metadata": {"sha256": fields["Metadata.sha256"]},
                          "LastModified": fields["LastModified"]}))
elif operation == "list-objects-v2":
    assert option("--bucket") == "<bucket>"
    prefix = option("--prefix")
    modified = json.loads((root / "last-modified").read_text())
    entries = [
        {"Key": path.relative_to(objects).as_posix(),
         "LastModified": modified.get(path.relative_to(objects).as_posix(),
                                      os.environ["TEST_LAST_MODIFIED"])}
        for path in objects.rglob("*.age")
        if path.relative_to(objects).as_posix().startswith(prefix)
    ]
    if "--query" in args:
        query = option("--query")
        cutoff = re.fullmatch(r"Contents\[\?LastModified < '([^']+)'\]\.\[Key\]", query)
        if cutoff:
            assert option("--output") == "text"
            for entry in entries:
                if entry["LastModified"] < cutoff[1]:
                    print(entry["Key"])
        else:
            assert query == "Contents[].Key" and option("--output") == "json"
            print(json.dumps([entry["Key"] for entry in entries]))
    else:
        print(json.dumps({"Contents": entries}))
elif operation == "delete-object":
    assert option("--bucket") == "<bucket>"
    key = option("--key")
    (objects / key).unlink()
    with (root / "deleted").open("a") as log:
        print(key, file=log)
else:
    sys.exit("unexpected storage operation")
"""


def seed_objects(root, entries):
    objects = root / "objects"
    (objects / "database").mkdir(parents=True, exist_ok=True)
    for key in entries:
        (objects / key).touch()
    (root / "last-modified").write_text(json.dumps(entries))
    return objects


@pytest.fixture
def offsite_backup(tmp_path):
    backups = tmp_path / "backups"
    scratch = tmp_path / "scratch"
    backups.mkdir()
    scratch.mkdir()
    seed_objects(
        tmp_path, {OLD_KEY: "2026-01-01T00:00:00Z", OTHER_KEY: "2026-01-01T00:00:00Z"}
    )
    for name, script in {
        "pg_dump": """\
if [ "${FAIL_STAGE:-}" = pg_dump ]; then
    echo 'pg_dump: test diagnostic' >&2
    exit 1
fi
while [ "$1" != "-f" ]; do shift; done
printf dump > "$2"
""",
        "pg_restore": 'test -s "$2" && [ "${FAIL_STAGE:-}" != dump ]',
        "age": """\
echo age >> "$TEST_DIR/calls"
[ "$1 $2 $3" = "--recipient <recipient> --output" ] || exit 2
[ "${FAIL_STAGE:-}" != age ] || {
    printf 'old diagnostic %.0s' $(seq 1 50) >&2
    printf 'request rejected: %s\n' "$TEST_PRIVATE_DETAIL" >&2
    exit 1
}
printf 'encrypted:' > "$4"
cat "$5" >> "$4"
""",
    }.items():
        fake = tmp_path / name
        fake.write_text("#!/bin/sh\n" + script + "\n")
        fake.chmod(0o755)
    aws = tmp_path / "aws"
    aws.write_text(f"#!{sys.executable}\n{FAKE_AWS}")
    aws.chmod(0o755)

    def backup(**overrides):
        return subprocess.run(
            ["sh", str(DEPLOY_DIR / "backup.sh"), "once"],
            env={
                **os.environ,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "BACKUP_DIR": str(backups),
                "BACKUP_RETENTION_DAYS": "14",
                "BACKUP_REMOTE_RETENTION_DAYS": "",
                "BACKUP_REMOTE_KEEP": "1",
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
                "AWS_SESSION_TOKEN": "<unrelated-token>",
                "TEST_DIR": str(tmp_path),
                "TEST_PRIVATE_DETAIL": "<endpoint> <bucket> <access-key> <secret-key> <recipient>",
                "TEST_LAST_MODIFIED": datetime.now(UTC).isoformat(),
                "FAIL_STAGE": "",
                **overrides,
            },
            capture_output=True,
            text=True,
        )

    return backup, backups, scratch


@pytest.mark.parametrize("retention", ["", "7"])
def test_backup_encrypts_verifies_and_rotates_offsite(
    offsite_backup, tmp_path, retention
):
    backup, backups, scratch = offsite_backup
    result = backup(BACKUP_REMOTE_RETENTION_DAYS=retention)

    assert result.returncode == 0
    assert "backup off-site verified" in result.stdout
    (dump,) = backups.glob("events_bot-*.dump")
    assert dump.read_bytes() == b"dump"
    assert (tmp_path / "uploaded-name").read_text().strip() == dump.name + ".age"
    ciphertext = (tmp_path / "objects/database" / (dump.name + ".age")).read_bytes()
    assert ciphertext == b"encrypted:dump"
    assert (tmp_path / "checksum").read_text() == hashlib.sha256(ciphertext).hexdigest()
    assert (tmp_path / "calls").read_text().splitlines() == [
        "age",
        "cp",
        "get-object",
        "list-objects-v2",
        "delete-object",
    ]
    assert (tmp_path / "deleted").read_text().splitlines() == [OLD_KEY]
    assert not (tmp_path / "objects" / OLD_KEY).exists()
    assert (tmp_path / "objects" / OTHER_KEY).exists()
    assert not list(scratch.iterdir())
    assert (backups / "offsite" / "verified").is_file()


@pytest.mark.parametrize(
    ("stage", "message"),
    [
        ("missing", "configuration incomplete"),
        ("retention", "invalid BACKUP_REMOTE_RETENTION_DAYS"),
        ("keep", "invalid BACKUP_REMOTE_KEEP"),
        ("last-modified", "invalid LastModified"),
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
    if stage == "keep":
        overrides["BACKUP_REMOTE_KEEP"] = "0"
    if stage == "last-modified":
        overrides["TEST_LAST_MODIFIED"] = "invalid"

    result = backup(**overrides)

    assert result.returncode == 0
    assert "ERROR off-site backup" in result.stderr
    assert message in result.stderr
    assert "backup off-site verified" not in result.stdout
    for private in (
        "<endpoint>",
        "<bucket>",
        "<access-key>",
        "<secret-key>",
        "<recipient>",
    ):
        assert private not in result.stdout + result.stderr
    if stage in {"age", "cp", "get-object", "list-objects-v2", "delete-object"}:
        assert "request rejected:" in result.stderr
        assert "[redacted]" in result.stderr
        assert len(result.stderr.strip()) < 350
    assert not old.exists()
    assert len(list(backups.iterdir())) == 1
    assert not list(scratch.iterdir())
    assert not (tmp_path / "deleted").exists()
    if stage in {"missing", "retention", "keep"}:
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


@pytest.mark.parametrize("keep", ["", "3"])
def test_offsite_retention_keeps_newest_by_utc_key(offsite_backup, tmp_path, keep):
    backup, _, _ = offsite_backup
    old = [
        f"database/events_bot-202601{day:02d}-000000-a1b2c3.dump.age"
        for day in range(2, 10)
    ]
    recent = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y%m%d-%H%M%S")
    recent_key = f"database/events_bot-{recent}-a1b2c3.dump.age"
    objects = seed_objects(
        tmp_path,
        {
            **{key: "2026-01-01T00:00:00Z" for key in reversed(old)},
            OLD_KEY: "2026-01-01T00:00:00Z",
            OTHER_KEY: "2026-01-01T00:00:00Z",
            recent_key: "2026-01-01T00:00:00Z",
        },
    )

    result = backup(BACKUP_REMOTE_KEEP=keep)

    assert "backup off-site verified" in result.stdout
    count = int(keep or 7) - 2
    assert set((tmp_path / "deleted").read_text().splitlines()) == {
        OLD_KEY,
        *old[:-count],
    }
    assert all(
        (objects / key).is_file() for key in [OTHER_KEY, recent_key, *old[-count:]]
    )


@pytest.mark.parametrize(("retention", "pruned_ages"), [("", {31}), ("28", {29, 31})])
def test_offsite_retention_checks_age_beyond_keep_floor(
    offsite_backup, tmp_path, retention, pruned_ages
):
    backup, _, _ = offsite_backup
    now = datetime.now(UTC)
    keys = {
        days: f"database/events_bot-{now - timedelta(days=days):%Y%m%d-%H%M%S}-a1b2c3.dump.age"
        for days in (1, 29, 31)
    }
    objects = seed_objects(tmp_path, dict.fromkeys(keys.values(), now.isoformat()))

    result = backup(BACKUP_REMOTE_KEEP="2", BACKUP_REMOTE_RETENTION_DAYS=retention)

    assert "backup off-site verified" in result.stdout
    assert set((tmp_path / "deleted").read_text().splitlines()) == {
        OLD_KEY,
        *(keys[days] for days in pruned_ages),
    }
    assert {days for days, key in keys.items() if (objects / key).is_file()} == (
        keys.keys() - pruned_ages
    )


def test_clock_ahead_skips_pruning_after_verification(offsite_backup, tmp_path):
    backup, backups, _ = offsite_backup
    result = backup(
        TEST_LAST_MODIFIED=(datetime.now(UTC) - timedelta(hours=2)).isoformat()
    )

    assert result.returncode == 0
    assert "ERROR off-site backup: BACKUP OFFSITE PRUNE SKIPPED" in result.stderr
    assert "backup off-site verified" in result.stdout
    assert (tmp_path / "calls").read_text().splitlines() == ["age", "cp", "get-object"]
    assert (tmp_path / "objects" / OLD_KEY).exists()
    assert (backups / "offsite" / "verified").is_file()


def test_pg_dump_stderr_is_logged(offsite_backup):
    backup, _, _ = offsite_backup
    result = backup(FAIL_STAGE="pg_dump")

    assert result.returncode != 0
    assert "pg_dump: test diagnostic" in result.stderr


FAKE_RECOVERY = """\
import hashlib
import json
import os
from pathlib import Path
import sys

command = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(os.environ["TEST_DIR"])
failure = os.environ.get("RESTORE_FAILURE")
raw_dump = b"mock custom dump"
ciphertext = b"cipher:" + raw_dump

def record(message):
    with (root / "recovery-calls").open("a") as log:
        print(message, file=log)

if command == "git":
    if "--git-path" in args:
        assert args[-1] == "events-deployed-events_bot"
        print(root / "deployed-ref")
    else:
        assert args[-1] == "known-good^{commit}"
        print("abcdef0123456789abcdef0123456789abcdef01")
elif command == "aws":
    assert os.environ["AWS_ACCESS_KEY_ID"] == "<recovery-access>"
    assert os.environ["AWS_SECRET_ACCESS_KEY"] == "<recovery-secret>"
    assert os.environ["AWS_SESSION_TOKEN"] == "<recovery-token>"
    assert args[args.index("--version-id") + 1] == "<object-version>"
    if failure == "download":
        sys.exit("denied: " + " ".join(os.environ[key] for key in
                 ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")))
    Path(args[-1]).write_bytes(ciphertext)
    digest = "corrupt" if failure == "checksum" else hashlib.sha256(ciphertext).hexdigest()
    print(json.dumps({"ContentLength": len(ciphertext), "Metadata": {"sha256": digest}}))
elif command == "age":
    assert args[args.index("--identity") + 1] == os.environ["BACKUP_AGE_IDENTITY_FILE"]
    assert Path(args[-1]).read_bytes() == ciphertext
    Path(args[args.index("--output") + 1]).write_bytes(raw_dump)
    record("decrypt")
    if failure in {"wrong key", "corrupt ciphertext"}:
        sys.exit(failure)
elif command == "node":
    assert Path.cwd() == Path(os.environ["NUMER_FUNCTIONS_DIR"])
    script = sys.stdin.read()
    assert ".where('type', '==', 'account.deleted')" in script
    assert "event.get('issuer')" in script and "event.get('subject')" in script
    assert "GCLOUD_PROJECT" in script
    print(json.dumps({"issuer": "https://securetoken.google.com/test-project",
                      "ids": ["deleted_numer", "deleted_live"]}))
    record("ledger")
elif command == "docker":
    assert args[0] == "compose"
    assert os.environ["EVENTS_IMAGE_REF"] == "abcdef0123456789abcdef0123456789abcdef01"
    assert args[args.index("--env-file") + 1] == os.environ["ENV_FILE"]
    if "stop" in args:
        assert args[-3:] == ["events-web", "bot", "backup"]
        record("stop")
    elif "run" in args:
        assert {"--no-deps", "--pull", "never", "-T"} <= set(args)
        assert args[-5:] == ["events-web", "python", "-m",
                             "app.services.accounts.restore_account_deletions", "events_restore_candidate"]
        assert json.load(sys.stdin) == {
            "issuer": "https://securetoken.google.com/test-project",
            "ids": ["deleted_live", "deleted_numer"],
        }
        record("image restore")
        if failure == "image":
            sys.exit("restore image rejected dump")
    elif "exec" in args and "pg_dump" in args:
        record("safety dump")
        sys.stdout.buffer.write(raw_dump)
    elif "exec" in args and "pg_restore" in args:
        assert sys.stdin.buffer.read() == raw_dump
        if "--list" in args:
            record("check archive")
            if failure == "invalid archive":
                sys.exit(failure)
        else:
            assert "--dbname=events_restore_candidate" in args
            assert {"--no-owner", "--exit-on-error", "--single-transaction"} <= set(args)
            record("stage dump")
    elif "exec" in args and "psql" in args:
        sql = sys.stdin.read()
        if "processed_account_events" in sql:
            print('["deleted_live"]')
            record("live ledger")
        elif "CREATE DATABASE" in sql:
            record("create candidate")
        elif sql.count("ALTER DATABASE") == 2:
            assert {"--single-transaction", "--file=-"} <= set(args)
            record("swap")
        else:
            sys.exit("unexpected psql command")
    elif "exec" in args and "POSTGRES_DB" in " ".join(args):
        print("test-live")
    else:
        sys.exit("unexpected compose command")
else:
    sys.exit("unexpected recovery command")
"""


@pytest.fixture
def recovery(tmp_path, monkeypatch):
    for name in ("git", "aws", "age", "node", "docker"):
        command = tmp_path / name
        command.write_text(f"#!{sys.executable}\n{FAKE_RECOVERY}")
        command.chmod(0o755)
    for name in ("production's env", "private identity"):
        (tmp_path / name).touch()
    credentials = tmp_path / "recovery credentials"
    credentials.write_text(
        "[default]\n"
        "aws_access_key_id = <recovery-access>\n"
        "aws_secret_access_key = <recovery-secret>\n"
        "aws_session_token = <recovery-token>\n"
    )
    credentials.chmod(0o600)
    (tmp_path / "deployed-ref").write_text("known-good\n")
    functions = tmp_path / "functions checkout"
    functions.mkdir()
    for key, value in {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "TEST_DIR": str(tmp_path),
        "ENV_FILE": str(tmp_path / "production's env"),
        "COMPOSE_PROJECT_NAME": "events_bot",
        "BACKUP_OBJECT_KEY": OLD_KEY,
        "BACKUP_OBJECT_VERSION_ID": "<object-version>",
        "BACKUP_AGE_IDENTITY_FILE": str(tmp_path / "private identity"),
        "BACKUP_S3_ENDPOINT": "<endpoint>",
        "BACKUP_S3_BUCKET": "<bucket>",
        "BACKUP_S3_REGION": "<region>",
        "BACKUP_S3_ACCESS_KEY_ID": "<backup-access>",
        "BACKUP_S3_SECRET_ACCESS_KEY": "<backup-secret>",
        "RESTORE_S3_CREDENTIALS_FILE": str(credentials),
        "AWS_SESSION_TOKEN": "<unrelated-token>",
        "NUMER_FUNCTIONS_DIR": str(functions),
        "GCLOUD_PROJECT": "test-project",
    }.items():
        monkeypatch.setenv(key, value)
    return tmp_path / "private recovery"


def run_restore(action, workspace):
    return subprocess.run(
        [
            "sh",
            "-c",
            '"$@"; status=$?; echo caller-alive; exit "$status"',
            "caller",
            str(DEPLOY_DIR / "restore_offsite.sh"),
            action,
            str(workspace),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_restore_uses_deployed_image_before_offline_database_swap(recovery):
    for action in ("prepare", "export", "install"):
        result = run_restore(action, recovery)
        assert "caller-alive" in result.stdout
        assert result.returncode == 0, result.stdout + result.stderr

    restart = next(
        line
        for line in result.stdout.splitlines()
        if line.startswith("EVENTS_IMAGE_REF=")
    )
    assert shlex.split(restart) == [
        "EVENTS_IMAGE_REF=abcdef0123456789abcdef0123456789abcdef01",
        "docker",
        "compose",
        "--env-file",
        os.environ["ENV_FILE"],
        "-p",
        "events_bot",
        "-f",
        str(DEPLOY_DIR.parent / "docker/docker-compose.prod.yml"),
        "up",
        "-d",
        "--no-deps",
        "--no-build",
        "--pull",
        "never",
        "events-web",
        "bot",
        "backup",
    ]
    assert (recovery.parent / "recovery-calls").read_text().splitlines() == [
        "decrypt",
        "check archive",
        "stop",
        "safety dump",
        "check archive",
        "live ledger",
        "ledger",
        "decrypt",
        "check archive",
        "stop",
        "create candidate",
        "stage dump",
        "image restore",
        "swap",
    ]
    assert recovery.stat().st_mode & 0o777 == 0o700
    assert sorted(path.name for path in recovery.iterdir()) == [
        "backup.age",
        "deletions.json",
        "deployed-ref",
        "live-db",
        "pre-restore-deletions.json",
        "pre-restore.dump",
    ]


def test_restore_image_failure_removes_plaintext_and_leaves_live_db_untouched(
    recovery,
    monkeypatch,
):
    for action in ("prepare", "export"):
        result = run_restore(action, recovery)
        assert result.returncode == 0, result.stderr
    monkeypatch.setenv("RESTORE_FAILURE", "image")

    result = run_restore("install", recovery)

    assert result.returncode != 0
    assert "caller-alive" in result.stdout
    assert "restore image rejected dump" in result.stderr
    calls = (recovery.parent / "recovery-calls").read_text().splitlines()
    assert calls[-1] == "image restore"
    assert "swap" not in calls
    assert not list(recovery.glob(".restore.*"))


def test_restore_invalid_download_keeps_caller_alive_and_does_not_stop_services(
    recovery,
    monkeypatch,
):
    monkeypatch.setenv("RESTORE_FAILURE", "checksum")

    result = run_restore("prepare", recovery)

    assert result.returncode != 0
    assert "checksum mismatch" in result.stderr
    assert "caller-alive" in result.stdout
    assert not (recovery.parent / "recovery-calls").exists()
    assert not list(recovery.glob(".restore.*"))


@pytest.mark.parametrize(
    "failure", ["wrong key", "corrupt ciphertext", "invalid archive"]
)
def test_restore_validates_snapshot_before_stopping_writers(
    recovery, monkeypatch, failure
):
    monkeypatch.setenv("RESTORE_FAILURE", failure)

    result = run_restore("prepare", recovery)

    assert result.returncode != 0
    assert failure in result.stderr
    assert "stop" not in (recovery.parent / "recovery-calls").read_text().splitlines()
    assert not list(recovery.iterdir())


def test_recovery_storage_errors_redact_credentials_from_file(recovery, monkeypatch):
    monkeypatch.setenv("RESTORE_FAILURE", "download")

    result = run_restore("prepare", recovery)

    assert result.returncode != 0
    assert "download failed: denied: [redacted] [redacted] [redacted]" in result.stderr
    assert not (recovery.parent / "recovery-calls").exists()


def test_restore_checks_dump_revisions_before_migrations_or_replay(monkeypatch):
    from alembic.config import Config
    from sqlalchemy.engine import make_url

    from app.services.accounts import restore_account_deletions as recovery

    config = Config()
    target_url = make_url("postgresql+asyncpg:///candidate")
    revisions = ("unknown_revision",)
    engine = MagicMock()
    connection = engine.connect.return_value.__aenter__.return_value
    connection.run_sync = AsyncMock(return_value=revisions)
    engine.dispose = AsyncMock()
    monkeypatch.setattr(recovery, "create_async_engine", Mock(return_value=engine))
    check = Mock(side_effect=recovery.RestoreError("unknown revision"))
    migrate = Mock()
    current = Mock()
    replay = AsyncMock()
    monkeypatch.setattr(recovery, "check_dump_revisions", check)
    monkeypatch.setattr(recovery.command, "upgrade", migrate)
    monkeypatch.setattr(recovery.command, "current", current)
    monkeypatch.setattr(recovery, "replay_deletions", replay)

    with pytest.raises(recovery.RestoreError, match="unknown revision"):
        asyncio.run(
            recovery.restore(config, target_url, "test-issuer", ["deleted_test"])
        )

    check.assert_called_once_with(config, revisions)
    migrate.assert_not_called()
    current.assert_not_called()
    replay.assert_not_awaited()
    engine.dispose.assert_awaited_once()


@pytest.mark.parametrize("revision", ["unknown_revision", "20261128_", None])
def test_restore_rejects_dump_revisions_outside_exact_image_history(revision):
    from alembic.config import Config

    from app.services.accounts.restore_account_deletions import (
        RestoreError,
        check_dump_revisions,
    )

    config = Config(str(DEPLOY_DIR.parent / "backend/alembic.ini"))
    revisions = (revision,) if revision else ()

    with pytest.raises(RestoreError, match="history"):
        check_dump_revisions(config, revisions)


def test_restore_accepts_an_older_revision_in_image_history():
    from alembic.config import Config

    from app.services.accounts.restore_account_deletions import check_dump_revisions

    config = Config(str(DEPLOY_DIR.parent / "backend/alembic.ini"))
    check_dump_revisions(config, ("20261128_0001",))
