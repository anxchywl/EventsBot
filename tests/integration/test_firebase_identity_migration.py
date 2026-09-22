import asyncio
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
IDENTITY_REVISION = "20261127_0001"


async def _has_identity_table() -> bool:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(
                lambda sync_conn: inspect(sync_conn).has_table("user_identities")
            )
    finally:
        await engine.dispose()


def test_identity_table_downgrades_and_upgrades(monkeypatch):
    # alembic env.py reads the url from the cached app settings
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    get_settings.cache_clear()
    config = Config(str(ALEMBIC_INI))
    previous = ScriptDirectory.from_config(config).get_revision(IDENTITY_REVISION)
    try:
        command.downgrade(config, previous.down_revision)
        assert asyncio.run(_has_identity_table()) is False
        command.upgrade(config, "head")
        assert asyncio.run(_has_identity_table()) is True
    finally:
        get_settings.cache_clear()
