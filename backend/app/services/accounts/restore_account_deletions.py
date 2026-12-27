from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.config import get_settings
from app.services.accounts.account_deletion import (
    apply_account_deletion,
    firebase_issuer,
    is_processed,
)

DELETION_PREFIX = "deleted_"


class RestoreError(RuntimeError):
    pass


def check_dump_revisions(config: Config, revisions: tuple[str, ...]) -> None:
    history = {
        entry.revision for entry in ScriptDirectory.from_config(config).walk_revisions()
    }
    if not revisions or not history.issuperset(revisions):
        raise RestoreError("dump revision is absent from the deployed image's history")


def parse_deletions(data: object, expected_issuer: str) -> list[str]:
    if (
        not isinstance(data, dict)
        or not expected_issuer
        or data.get("issuer") != expected_issuer
    ):
        raise RestoreError("deletion export issuer does not match the deployed image")
    ids = data.get("ids")
    if not isinstance(ids, list) or not all(
        isinstance(event_id, str)
        and event_id.startswith(DELETION_PREFIX)
        and len(DELETION_PREFIX) < len(event_id) <= 128
        and "\0" not in event_id
        for event_id in ids
    ):
        raise RestoreError("expected a list of valid deletion IDs")
    return sorted(set(ids))


async def replay_deletions(session: AsyncSession, issuer: str, ids: list[str]) -> None:
    for event_id in ids:
        if not await is_processed(session, event_id):
            await apply_account_deletion(
                session,
                event_id=event_id,
                issuer=issuer,
                subject=event_id.removeprefix(DELETION_PREFIX),
            )


async def restore(config: Config, target_url: URL, issuer: str, ids: list[str]) -> None:
    engine = create_async_engine(target_url)
    try:
        async with engine.connect() as connection:
            revisions = await connection.run_sync(
                lambda sync: MigrationContext.configure(sync).get_current_heads()
            )
        check_dump_revisions(config, revisions)
        await asyncio.to_thread(command.upgrade, config, "head")
        await asyncio.to_thread(command.current, config, check_heads=True)
        async with AsyncSession(engine) as session, session.begin():
            await replay_deletions(session, issuer, ids)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migrate a staged dump and replay deletions offline."
    )
    parser.add_argument("database")
    args = parser.parse_args()
    settings = get_settings()
    live_url = make_url(settings.database_url)
    if args.database == live_url.database:
        parser.error("restore requires a separate staging database")

    issuer = firebase_issuer(settings.firebase_project_id)
    try:
        ids = parse_deletions(json.load(sys.stdin), issuer)
        target_url = live_url.set(database=args.database)
        os.environ["DATABASE_URL"] = target_url.render_as_string(hide_password=False)
        get_settings.cache_clear()
        config = Config(str(Path(__file__).resolve().parents[3] / "alembic.ini"))
        asyncio.run(restore(config, target_url, issuer, ids))
    except json.JSONDecodeError:
        parser.error("expected a JSON deletion export")
    except RestoreError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
