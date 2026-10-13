import os
from pathlib import Path
import shutil
import subprocess

import pytest


DEPLOY_DIR = Path(__file__).resolve().parents[2] / "deploy"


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
