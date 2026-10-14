from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from configparser import ConfigParser, Error as ConfigError
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

PREFIX = "database/events_bot-"
KEY_PATTERN = re.compile(PREFIX + r"([0-9]{8}-[0-9]{6})-[A-Za-z0-9]{6}\.dump\.age")
TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S"


class OffsiteError(RuntimeError):
    pass


def required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value.strip():
        raise OffsiteError("configuration incomplete")
    return value


def positive_count(name: str, default: str) -> int:
    value = os.environ.get(name) or default
    if not re.fullmatch(r"[1-9][0-9]*", value):
        raise OffsiteError(f"invalid {name}")
    return int(value)


def stderr_tail(stderr: str | bytes, env: dict[str, str] | None = None) -> str:
    if isinstance(stderr, bytes):
        stderr = stderr.decode(errors="replace")
    stderr = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", stderr)
    stderr = "".join(char for char in stderr if char.isprintable() or char.isspace())
    sensitive = {
        os.environ.get(name, "")
        for name in (
            "BACKUP_S3_ENDPOINT",
            "BACKUP_S3_BUCKET",
            "BACKUP_S3_ACCESS_KEY_ID",
            "BACKUP_S3_SECRET_ACCESS_KEY",
            "BACKUP_AGE_RECIPIENT",
            "BACKUP_AGE_IDENTITY_FILE",
            "RESTORE_S3_CREDENTIALS_FILE",
            "PGPASSWORD",
        )
    }
    sensitive.update(
        value
        for name in (
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_SESSION_TOKEN",
            "AWS_SECURITY_TOKEN",
        )
        for environment in (os.environ, env or {})
        if (value := environment.get(name))
    )
    try:
        sensitive.add(urlsplit(os.environ.get("BACKUP_S3_ENDPOINT", "")).hostname or "")
    except ValueError:
        pass
    pattern = "|".join(
        [r"(?:https?|s3)://[^\s\"'<>]+"]
        + [
            re.escape(value)
            for value in sorted(sensitive, key=len, reverse=True)
            if value
        ]
    )
    redacted = re.sub(pattern, "[redacted]", stderr, flags=re.IGNORECASE)
    return " ".join(redacted.split())[-240:]


def run(step: str, args: list[str], env: dict[str, str] | None = None) -> str:
    try:
        return subprocess.run(
            args, check=True, capture_output=True, text=True, env=env, timeout=900
        ).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        tail = stderr_tail(error.stderr or "", env)
        detail = f": {tail}" if tail else ""
        raise OffsiteError(f"{step} failed{detail}") from None
    except (OSError, UnicodeError):
        raise OffsiteError(f"{step} failed") from None


def fingerprint(path: Path) -> tuple[int, str]:
    with path.open("rb") as file:
        return path.stat().st_size, hashlib.file_digest(file, "sha256").hexdigest()


def recovery_credentials() -> dict[str, str]:
    config = ConfigParser(interpolation=None)
    try:
        with Path(required("RESTORE_S3_CREDENTIALS_FILE")).open() as file:
            config.read_file(file)
        profile = config["default"]
        access_key = profile["aws_access_key_id"]
        secret_key = profile["aws_secret_access_key"]
        token = profile.get("aws_session_token")
        if not access_key or not secret_key:
            raise ValueError
    except (OSError, ConfigError, KeyError, ValueError):
        raise OffsiteError("invalid recovery credentials file") from None
    credentials = {"AWS_ACCESS_KEY_ID": access_key, "AWS_SECRET_ACCESS_KEY": secret_key}
    if token:
        credentials["AWS_SESSION_TOKEN"] = token
    return credentials


class Storage:
    def __init__(self, *, recovery: bool = False) -> None:
        self.bucket = required("BACKUP_S3_BUCKET")
        self.command = [
            "aws",
            "--endpoint-url",
            required("BACKUP_S3_ENDPOINT"),
            "--region",
            required("BACKUP_S3_REGION"),
        ]
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("AWS_")
        }
        self.env.update(
            AWS_CONFIG_FILE=os.devnull,
            AWS_SHARED_CREDENTIALS_FILE=os.devnull,
            AWS_EC2_METADATA_DISABLED="true",
            AWS_PAGER="",
            AWS_REQUEST_CHECKSUM_CALCULATION="when_required",
            AWS_RESPONSE_CHECKSUM_VALIDATION="when_required",
        )
        if recovery:
            self.env.update(recovery_credentials())
        else:
            self.env.update(
                AWS_ACCESS_KEY_ID=required("BACKUP_S3_ACCESS_KEY_ID"),
                AWS_SECRET_ACCESS_KEY=required("BACKUP_S3_SECRET_ACCESS_KEY"),
            )

    def call(self, step: str, *args: str) -> str:
        return run(step, [*self.command, *args], self.env)

    def upload(self, key: str, path: Path, checksum: str) -> None:
        self.call(
            "upload",
            "s3",
            "cp",
            str(path),
            f"s3://{self.bucket}/{key}",
            "--metadata",
            f"sha256={checksum}",
            "--only-show-errors",
        )

    def download(
        self,
        key: str,
        path: Path,
        *,
        expected: tuple[int, str] | None = None,
        version: str = "",
    ) -> dict:
        args = ["s3api", "get-object", "--bucket", self.bucket, "--key", key]
        if version:
            args.extend(("--version-id", version))
        output = self.call("download", *args, "--output", "json", str(path))
        metadata = json.loads(output)
        if not isinstance(metadata, dict) or not isinstance(
            metadata.get("Metadata"), dict
        ):
            raise OffsiteError("download returned invalid metadata")
        object_fingerprint = (
            metadata.get("ContentLength"),
            metadata["Metadata"].get("sha256"),
        )
        if object_fingerprint != fingerprint(path) or (
            expected is not None and object_fingerprint != expected
        ):
            raise OffsiteError("size or checksum mismatch")
        return metadata

    def prune(self, current_key: str, cutoff: str, keep: int) -> None:
        output = self.call(
            "retention",
            "s3api",
            "list-objects-v2",
            "--bucket",
            self.bucket,
            "--prefix",
            PREFIX,
            "--query",
            "Contents[].Key",
            "--output",
            "json",
        )
        keys = json.loads(output)
        if (
            not isinstance(keys, list)
            or not all(isinstance(key, str) for key in keys)
            or current_key not in keys
        ):
            raise OffsiteError("retention returned an invalid listing")
        backups = sorted(
            {(match[1], key) for key in keys if (match := KEY_PATTERN.fullmatch(key))},
            reverse=True,
        )
        for timestamp, key in backups[keep:]:
            if timestamp < cutoff and key != current_key:
                self.call(
                    "retention",
                    "s3api",
                    "delete-object",
                    "--bucket",
                    self.bucket,
                    "--key",
                    key,
                )


def backup(source: Path, marker: Path) -> None:
    recipient = required("BACKUP_AGE_RECIPIENT")
    days = positive_count("BACKUP_REMOTE_RETENTION_DAYS", "30")
    if days > 9999:
        raise OffsiteError("invalid BACKUP_REMOTE_RETENTION_DAYS")
    keep = positive_count("BACKUP_REMOTE_KEEP", "7")
    storage = Storage()
    key = f"database/{source.name}.age"
    with TemporaryDirectory(prefix="events-offsite.") as directory:
        encrypted = Path(directory) / "backup.age"
        run(
            "encryption",
            ["age", "--recipient", recipient, "--output", str(encrypted), str(source)],
        )
        expected = fingerprint(encrypted)
        storage.upload(key, encrypted, expected[1])
        # multipart etags do not verify the full object
        encrypted.unlink()
        metadata = storage.download(key, encrypted, expected=expected)
        try:
            modified = datetime.fromisoformat(metadata["LastModified"])
            if modified.tzinfo is None:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise OffsiteError("download returned invalid LastModified") from None
        now = datetime.now(UTC)
        if now - modified > timedelta(hours=1):
            print(
                "ERROR off-site backup: BACKUP OFFSITE PRUNE SKIPPED: local clock is ahead of storage",
                file=sys.stderr,
            )
        else:
            storage.prune(
                key, (now - timedelta(days=days)).strftime(TIMESTAMP_FORMAT), keep
            )
    marker.parent.mkdir(exist_ok=True)
    marker.touch()
    print(f"backup off-site verified: {source.name}.age")


def main() -> int:
    action, first, second = sys.argv[1:]
    try:
        if action == "backup":
            backup(Path(first), Path(second))
        elif action == "download" and KEY_PATTERN.fullmatch(first):
            Storage(recovery=True).download(
                first,
                Path(second),
                version=os.environ.get("BACKUP_OBJECT_VERSION_ID", ""),
            )
        else:
            raise OffsiteError("invalid backup object key or action")
    except OffsiteError as error:
        print(f"ERROR off-site backup: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print(
            "ERROR off-site backup: invalid data or file operation failed",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
