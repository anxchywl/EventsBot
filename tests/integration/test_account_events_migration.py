import asyncio
import json
import os
from datetime import date, time
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.models.account_event import ProcessedAccountEvent
from app.models.event import Event, EventCategory
from app.models.user import User
from app.services.accounts.account_deletion import REMOVED_USER_TELEGRAM_ID

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
PREVIOUS_REVISION = "20261127_0001"
CATEGORY_SLUG = "removed-user-test"


async def _state() -> tuple[bool, int]:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            has_table = await conn.run_sync(
                lambda sync_conn: inspect(sync_conn).has_table(
                    "processed_account_events"
                )
            )
            removed = await conn.scalar(
                select(func.count())
                .select_from(User)
                .where(User.telegram_id == REMOVED_USER_TELEGRAM_ID)
            )
            return has_table, removed
    finally:
        await engine.dispose()


async def _add_removed_user_event() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            removed_id = await session.scalar(
                select(User.id).where(User.telegram_id == REMOVED_USER_TELEGRAM_ID)
            )
            category = EventCategory(name="Removed test", slug=CATEGORY_SLUG)
            session.add(category)
            await session.flush()
            session.add(
                Event(
                    creator_user_id=removed_id,
                    category_id=category.id,
                    title="Kept",
                    description="Kept",
                    event_date=date(2099, 1, 1),
                    event_time=time(10, 0),
                    location="Hall",
                    organizer_name="Club",
                )
            )
            await session.commit()
    finally:
        await engine.dispose()


async def _remove_removed_user_event() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            category_ids = select(EventCategory.id).where(
                EventCategory.slug == CATEGORY_SLUG
            )
            await session.execute(
                delete(Event).where(Event.category_id.in_(category_ids))
            )
            await session.execute(
                delete(EventCategory).where(EventCategory.slug == CATEGORY_SLUG)
            )
            await session.commit()
    finally:
        await engine.dispose()


@pytest.fixture
def alembic_config(monkeypatch):
    # alembic env.py reads the url from the cached app settings
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    get_settings.cache_clear()
    yield Config(str(ALEMBIC_INI))
    get_settings.cache_clear()


def test_account_events_migration_downgrades_and_upgrades(alembic_config):
    try:
        command.downgrade(alembic_config, PREVIOUS_REVISION)
        assert asyncio.run(_state()) == (False, 0)
    finally:
        command.upgrade(alembic_config, "head")
    assert asyncio.run(_state()) == (True, 1)


def test_downgrade_refuses_while_the_removed_user_owns_events(alembic_config):
    asyncio.run(_add_removed_user_event())
    try:
        with pytest.raises(RuntimeError, match="belong to the removed user"):
            command.downgrade(alembic_config, PREVIOUS_REVISION)
        assert asyncio.run(_state()) == (True, 1)
    finally:
        asyncio.run(_remove_removed_user_event())


@pytest.fixture
def recovery_database(monkeypatch):
    live_url = make_url(TEST_DATABASE_URL)
    database = f"restore_test_{uuid4().hex}"
    target_url = live_url.set(database=database)

    async def administer(statement):
        engine = create_async_engine(
            live_url.set(database="postgres"), isolation_level="AUTOCOMMIT"
        )
        try:
            async with engine.connect() as connection:
                await connection.exec_driver_sql(statement)
        finally:
            await engine.dispose()

    asyncio.run(administer(f'CREATE DATABASE "{database}"'))
    try:
        with monkeypatch.context() as config_env:
            config_env.setenv(
                "DATABASE_URL", target_url.render_as_string(hide_password=False)
            )
            get_settings.cache_clear()
            command.upgrade(Config(str(ALEMBIC_INI)), PREVIOUS_REVISION)
        yield live_url, target_url
    finally:
        get_settings.cache_clear()
        asyncio.run(administer(f'DROP DATABASE "{database}" WITH (FORCE)'))


def test_restore_migrates_and_replays_only_in_the_candidate(recovery_database):
    live_url, target_url = recovery_database
    event_id = f"deleted_{uuid4().hex}"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.services.accounts.restore_account_deletions",
            target_url.database,
        ],
        env={
            **os.environ,
            "DATABASE_URL": live_url.render_as_string(hide_password=False),
            "FIREBASE_PROJECT_ID": "test-project",
        },
        input=json.dumps(
            {
                "issuer": "https://securetoken.google.com/test-project",
                "ids": [event_id],
            }
        ),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr

    async def processed(url):
        engine = create_async_engine(url)
        try:
            async with AsyncSession(engine) as session:
                return await session.get(ProcessedAccountEvent, event_id) is not None
        finally:
            await engine.dispose()

    assert asyncio.run(processed(target_url))
    assert not asyncio.run(processed(live_url))
