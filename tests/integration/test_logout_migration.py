import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from conftest import TEST_DATABASE_URL
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
PREVIOUS_REVISION = "20261128_0001"
REVISION = "20261228_0001"
REMOVED = -(2**62)


async def _run(url, *statements, **options):
    engine = create_async_engine(url, poolclass=NullPool, **options)
    try:
        async with engine.begin() as connection:
            result = None
            for statement in statements:
                result = await connection.execute(text(statement))
            return result.all() if result is not None and result.returns_rows else None
    finally:
        await engine.dispose()


@pytest.fixture
def database(monkeypatch):
    live = make_url(TEST_DATABASE_URL)
    name = f"logout_test_{uuid4().hex}"
    target = live.set(database=name)

    def administer(statement):
        asyncio.run(
            _run(live.set(database="postgres"), statement, isolation_level="AUTOCOMMIT")
        )

    administer(f'CREATE DATABASE "{name}"')
    try:
        monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
        get_settings.cache_clear()
        config = Config(str(ALEMBIC_INI))
        command.upgrade(config, PREVIOUS_REVISION)
        yield config, target
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        administer(f'DROP DATABASE "{name}" WITH (FORCE)')


def _telegram_ids(target):
    rows = asyncio.run(_run(target, "SELECT first_name, telegram_id FROM users"))
    return {name: telegram_id for name, telegram_id in rows if name in NAMES}


NAMES = {"numer", "alone", "pair_old", "pair_new", "active"}


def test_logged_out_users_get_their_telegram_id_back(database, caplog):
    config, target = database
    asyncio.run(
        _run(
            target,
            "INSERT INTO users (first_name, telegram_id) VALUES "
            "('numer', 0), ('alone', -700001), ('pair_old', -700002), "
            "('pair_new', 700002), ('active', 700003)",
            "UPDATE users SET telegram_id = -id WHERE first_name = 'numer'",
        )
    )
    before = _telegram_ids(target)

    command.upgrade(config, REVISION)

    after = _telegram_ids(target)
    assert after == before | {"alone": 700001}
    marked = asyncio.run(
        _run(
            target,
            "SELECT first_name FROM users WHERE miniapp_logged_out_at IS NOT NULL",
        )
    )
    assert marked == [("alone",)]
    removed = asyncio.run(
        _run(target, f"SELECT count(*) FROM users WHERE telegram_id = {REMOVED}")
    )
    assert removed == [(1,)]

    command.downgrade(config, PREVIOUS_REVISION)
    assert _telegram_ids(target) == before

    command.upgrade(config, REVISION)
    assert _telegram_ids(target) == after
