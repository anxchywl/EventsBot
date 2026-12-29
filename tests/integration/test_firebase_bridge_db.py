import asyncio
import os
import time

import pytest
from fastapi import HTTPException
from numer_identity import FirebaseVerifier
from numer_identity.testing import (
    StaticKeySource,
    make_test_keypair,
    sign_token,
    valid_claims,
)
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.account_event import ProcessedAccountEvent
from app.models.identity import UserIdentity
from app.models.user import User
from app.web import firebase_bridge
from app.web.flutter_auth import require_flutter_admin, require_flutter_user
from app.web.routers.flutter_auth import session_profile

PROJECT_ID = "numer-test"
OTHER_PROJECT_ID = "numer-other"
PRIVATE_KEY, PUBLIC_KEY = make_test_keypair()


def _verifier(project_id: str) -> FirebaseVerifier:
    return FirebaseVerifier(
        project_id=project_id,
        key_source=StaticKeySource({"test": PUBLIC_KEY}),
        require_verified_email=False,
    )


def _bearer(uid: str, project_id: str = PROJECT_ID, **overrides) -> str:
    claims = valid_claims(project_id, uid, time.time(), **overrides)
    return f"Bearer {sign_token(claims, PRIVATE_KEY)}"


@pytest.fixture(autouse=True)
def firebase_verifier():
    firebase_bridge.verifier = _verifier(PROJECT_ID)
    yield
    firebase_bridge.verifier = None


async def _count(session: AsyncSession, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))


async def _stored_role(session: AsyncSession, user_id: int) -> str:
    return await session.scalar(select(User.role).where(User.id == user_id))


@pytest.mark.anyio
async def test_concurrent_first_requests_provision_one_user():
    uid = "firebase-race-uid"
    engines = [
        create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)
        for _ in range(2)
    ]

    async def first_request(engine):
        async with AsyncSession(engine, expire_on_commit=False) as session:
            user = await firebase_bridge.try_firebase_user(
                _bearer(uid, email="race@nu.edu.kz"), session
            )
            await session.commit()
            return user.id

    try:
        ids = await asyncio.gather(*(first_request(engine) for engine in engines))
        async with AsyncSession(engines[0]) as session:
            identities = (
                await session.scalars(
                    select(UserIdentity).where(UserIdentity.provider_subject == uid)
                )
            ).all()
        assert ids[0] == ids[1]
        assert len(identities) == 1
        assert identities[0].user_id == ids[0]
    finally:
        async with AsyncSession(engines[0]) as session:
            user_ids = select(UserIdentity.user_id).where(
                UserIdentity.provider_subject == uid
            )
            await session.execute(delete(User).where(User.id.in_(user_ids)))
            await session.commit()
        for engine in engines:
            await engine.dispose()


@pytest.mark.anyio
async def test_a_recent_student_is_read_without_a_lock_or_a_write(
    db_session, monkeypatch
):
    locks = []
    lock = firebase_bridge.advisory_lock

    async def counted(session, key):
        locks.append(key)
        await lock(session, key)

    monkeypatch.setattr(firebase_bridge, "advisory_lock", counted)
    async with db_session() as session:
        token = _bearer("recent-uid")
        first = await firebase_bridge.try_firebase_user(token, session)
        seen, taken = first.last_active_at, len(locks)
        again = await firebase_bridge.try_firebase_user(token, session)
        assert (again.id, again.last_active_at, len(locks)) == (first.id, seen, taken)

        first.last_active_at = seen - firebase_bridge.ACTIVE_EVERY
        await session.flush()
        later = await firebase_bridge.try_firebase_user(token, session)
        assert later.last_active_at > seen

        session.add(ProcessedAccountEvent(id="deleted_recent-uid"))
        await session.flush()
        with pytest.raises(HTTPException):
            await firebase_bridge.try_firebase_user(token, session)


@pytest.mark.anyio
async def test_same_uid_under_another_issuer_is_another_user(db_session):
    async with db_session() as session:
        first = await firebase_bridge.try_firebase_user(
            _bearer("shared-uid", email="a@gmail.com"), session
        )
        firebase_bridge.verifier = _verifier(OTHER_PROJECT_ID)
        second = await firebase_bridge.try_firebase_user(
            _bearer("shared-uid", OTHER_PROJECT_ID, email="b@gmail.com"), session
        )
        assert first.id != second.id


@pytest.mark.anyio
async def test_verified_email_alone_cannot_attach_a_telegram_account(
    db_session, make_user
):
    async with db_session() as session:
        existing = await make_user(
            session,
            telegram_id=7001,
            email="aruzhan@nu.edu.kz",
            first_name="Aruzhan",
        )
        users_before = await _count(session, User)

        attached = await firebase_bridge.try_firebase_user(
            _bearer("uid-attach", email="ARUZHAN@nu.edu.kz", name="Someone Else"),
            session,
        )
        again = await firebase_bridge.try_firebase_user(
            _bearer("uid-attach", email="aruzhan@nu.edu.kz"), session
        )

        assert attached.id != existing.id
        assert again.id == attached.id
        assert await _count(session, User) == users_before + 1
        assert attached.email is None
        assert attached.telegram_id == -attached.id


@pytest.mark.anyio
@pytest.mark.parametrize("linked_account", [False, True], ids=["provision", "reattach"])
async def test_deleted_uid_cannot_authenticate(db_session, make_user, linked_account):
    uid = "uid-deleted"
    email = "deleted@nu.edu.kz"
    authorization = _bearer(uid, email=email)
    async with db_session() as session:
        if linked_account:
            await make_user(session, telegram_id=7005, email=email)
        session.add(ProcessedAccountEvent(id=f"deleted_{uid}"))
        await session.commit()
        users_before = await _count(session, User)
        identities_before = await _count(session, UserIdentity)

        with pytest.raises(HTTPException) as denied:
            await require_flutter_user(authorization=authorization, session=session)

        assert denied.value.status_code == 401
        assert denied.value.detail == "Invalid session"
        assert await _count(session, User) == users_before
        assert await _count(session, UserIdentity) == identities_before


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("email", "email_verified"),
    [("student@nu.edu.kz", False), ("student@gmail.com", True)],
)
async def test_unverified_or_foreign_email_never_attaches(
    db_session, make_user, email, email_verified
):
    async with db_session() as session:
        existing = await make_user(session, telegram_id=7002, email=email)

        bridged = await firebase_bridge.try_firebase_user(
            _bearer("uid-no-attach", email=email, email_verified=email_verified),
            session,
        )

        assert bridged.id != existing.id
        assert bridged.is_verified is False
        assert bridged.email is None


@pytest.mark.anyio
async def test_second_uid_with_same_university_email_gets_own_user(
    db_session, make_user
):
    async with db_session() as session:
        existing = await make_user(session, telegram_id=7003, email="dana@nu.edu.kz")

        first = await firebase_bridge.try_firebase_user(
            _bearer("uid-dana-1", email="dana@nu.edu.kz"), session
        )
        second = await firebase_bridge.try_firebase_user(
            _bearer("uid-dana-2", email="dana@nu.edu.kz"), session
        )

        assert first.id != existing.id
        assert second.id != first.id
        assert second.id != existing.id
        assert second.email is None
        linked = await session.scalar(
            select(func.count())
            .select_from(UserIdentity)
            .where(UserIdentity.user_id == existing.id)
        )
        assert linked == 0


@pytest.mark.anyio
async def test_role_follows_token_and_never_touches_stored_role(db_session):
    async with db_session() as session:
        admin_bearer = _bearer("uid-role", numer_roles=["events:admin"])
        user = await require_flutter_user(authorization=admin_bearer, session=session)
        assert await require_flutter_admin(user=user) is user
        assert (await session_profile(user=user)).role == "admin"
        assert await _stored_role(session, user.id) == "user"

        plain = await require_flutter_user(
            authorization=_bearer("uid-role"), session=session
        )
        assert plain.id == user.id
        with pytest.raises(HTTPException) as denied:
            await require_flutter_admin(user=plain)
        assert denied.value.status_code == 403
        assert (await session_profile(user=plain)).role == "user"
        assert await _stored_role(session, user.id) == "user"


@pytest.mark.anyio
async def test_telegram_admin_email_does_not_grant_the_role(db_session, make_user):
    async with db_session() as session:
        telegram_admin = await make_user(
            session, telegram_id=7004, role="admin", email="coord@nu.edu.kz"
        )

        user = await require_flutter_user(
            authorization=_bearer("uid-coord", email="coord@nu.edu.kz"),
            session=session,
        )

        assert user.id != telegram_admin.id
        with pytest.raises(HTTPException) as denied:
            await require_flutter_admin(user=user)
        assert denied.value.status_code == 403
        assert (await session_profile(user=user)).role == "user"
        assert await _stored_role(session, telegram_admin.id) == "admin"


@pytest.mark.anyio
async def test_oversized_subject_is_rejected_before_any_write(db_session):
    async with db_session() as session:
        users_before = await _count(session, User)
        identities_before = await _count(session, UserIdentity)

        user = await firebase_bridge.try_firebase_user(_bearer("x" * 129), session)

        assert user is None
        assert await _count(session, User) == users_before
        assert await _count(session, UserIdentity) == identities_before
