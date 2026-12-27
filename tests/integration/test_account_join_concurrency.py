import asyncio
from uuid import uuid4

import pytest
from aiogram.types import User as TelegramUser
from conftest import TEST_DATABASE_URL
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.identity import UserIdentity
from app.models.user import User
from app.services.accounts.account_join import join_accounts, lock_users
from app.services.accounts.miniapp_accounts import sign_in
from app.services.accounts.telegram_account_links import (
    LinkOutcome,
    LinkPayload,
    link_telegram,
    unlink_telegram,
)

pytestmark = pytest.mark.anyio
ISSUER = "https://securetoken.google.com/numer-race"
FIRST, SECOND = 86000001, 86000002


@pytest.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    yield engine
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(delete(User).where(User.first_name == "Race"))
    await engine.dispose()


async def _add(engine, telegram_id=None, uid=None, **values):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        user = User(telegram_id=telegram_id or 0, first_name="Race", **values)
        session.add(user)
        await session.flush()
        if telegram_id is None:
            user.telegram_id = -user.id
        if uid is not None:
            session.add(
                UserIdentity(
                    user_id=user.id, provider_issuer=ISSUER, provider_subject=uid
                )
            )
        await session.commit()
        return user.id


async def _link(engine, uid, telegram_id):
    async with AsyncSession(engine) as session, session.begin():
        return await link_telegram(
            session,
            payload=LinkPayload(issuer=ISSUER, subject=uid, email=None),
            telegram_user=TelegramUser(id=telegram_id, is_bot=False, first_name="Race"),
        )


async def _sign_in(engine, account_id, telegram_id):
    async with AsyncSession(engine) as session, session.begin():
        return await sign_in(session, account_id=account_id, telegram_id=telegram_id)


async def _at_once(*work):
    return await asyncio.wait_for(asyncio.gather(*work), timeout=20)


async def _users(engine):
    async with AsyncSession(engine) as session:
        rows = await session.scalars(select(User).where(User.first_name == "Race"))
        return {user.telegram_id: user.id for user in rows}


async def test_two_telegram_accounts_want_one_numer_account(engine):
    for _ in range(5):
        uid = uuid4().hex
        telegram_ids = [FIRST, SECOND]
        await _add(engine, uid=uid)

        outcomes = await _at_once(*(_link(engine, uid, one) for one in telegram_ids))

        assert sorted(outcomes) == [LinkOutcome.LINKED, LinkOutcome.NUMER_TAKEN]
        winner = telegram_ids[outcomes.index(LinkOutcome.LINKED)]
        async with AsyncSession(engine) as session, session.begin():
            await unlink_telegram(
                session, issuer=ISSUER, subject=uid, telegram_id=winner
            )


async def test_two_numer_accounts_want_one_telegram_account(engine):
    uids = [uuid4().hex, uuid4().hex]
    for uid in uids:
        await _add(engine, uid=uid)

    outcomes = await _at_once(*(_link(engine, uid, FIRST) for uid in uids))

    assert sorted(outcomes) == [LinkOutcome.LINKED, LinkOutcome.TELEGRAM_TAKEN]


async def test_the_same_link_pressed_twice(engine):
    uid = uuid4().hex
    await _add(engine, uid=uid)

    outcomes = await _at_once(*(_link(engine, uid, FIRST) for _ in range(4)))

    assert outcomes.count(LinkOutcome.LINKED) == 1
    assert outcomes.count(LinkOutcome.ALREADY_LINKED) == 3
    assert list(await _users(engine)) == [FIRST]


async def test_a_login_and_a_link_at_once(engine):
    for telegram_id in range(86000010, 86000015):
        uid = uuid4().hex
        await _add(engine, uid=uid)
        await _add(engine, telegram_id)
        account_id = await _add(
            engine, email=f"{uid}@nu.edu.kz", is_verified=True, password_hash="hash"
        )

        outcome, refusal = await _at_once(
            _link(engine, uid, telegram_id), _sign_in(engine, account_id, telegram_id)
        )

        assert (outcome, refusal) == (LinkOutcome.LINKED, None)
        users = await _users(engine)
        assert users[telegram_id] == account_id
        async with AsyncSession(engine) as session:
            owner = await session.scalar(
                select(UserIdentity.user_id).where(UserIdentity.provider_subject == uid)
            )
        assert owner == account_id


# both ask for the same rows in opposite order
async def test_joins_of_the_same_pair_do_not_deadlock(engine):
    one, other = await _add(engine), await _add(engine)

    async def join(survivor_id, absorbed_id):
        async with AsyncSession(engine) as session, session.begin():
            users = await lock_users(session, (survivor_id, absorbed_id))
            if len(users) < 2:
                return False
            await join_accounts(
                session, survivor=users[survivor_id], absorbed=users[absorbed_id]
            )
            return True

    assert sorted(await _at_once(join(one, other), join(other, one))) == [False, True]
    assert len(await _users(engine)) == 1
