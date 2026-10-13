import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from numer_identity import FirebaseVerifier
from numer_identity.testing import (
    StaticKeySource,
    make_test_keypair,
    sign_token,
    valid_claims,
)
from sqlalchemy import func, select

from app.handlers import telegram_link
from app.models.comment import Comment
from app.models.favorite import Favorite
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.friend import FriendInvite, FriendRequest, Friendship
from app.models.identity import UserIdentity
from app.models.moderation import ModerationLog
from app.models.rating import Rating
from app.models.reminder import Reminder
from app.models.user import User
from app.services.events import update_event_status
from app.services.telegram_account_links import create_link_code
from app.web import firebase_bridge
from app.web.flutter_auth import require_flutter_admin, require_flutter_user
from app.web.routers.flutter_auth import create_telegram_link, session_profile

PROJECT_ID = "numer-test"
ISSUER = f"https://securetoken.google.com/{PROJECT_ID}"
PRIVATE_KEY, PUBLIC_KEY = make_test_keypair()


class FakeRedis:
    def __init__(self):
        self.store = {}

    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def get(self, key):
        return self.store.get(key)

    async def getdel(self, key):
        return self.store.pop(key, None)

    async def delete(self, key):
        self.store.pop(key, None)


@pytest.fixture(autouse=True)
def firebase_verifier():
    firebase_bridge.verifier = FirebaseVerifier(
        project_id=PROJECT_ID,
        key_source=StaticKeySource({"test": PUBLIC_KEY}),
        require_verified_email=False,
    )
    yield
    firebase_bridge.verifier = None


@pytest.fixture
def redis():
    fake = FakeRedis()
    with (
        patch.object(telegram_link, "get_redis", return_value=fake),
        patch("app.web.routers.flutter_auth.get_redis", return_value=fake),
        patch(
            "app.web.routers.flutter_auth.get_bot_username",
            AsyncMock(return_value="events_test_bot"),
        ),
    ):
        yield fake


def _bearer(uid: str, **overrides) -> str:
    claims = valid_claims(PROJECT_ID, uid, time.time(), **overrides)
    return f"Bearer {sign_token(claims, PRIVATE_KEY)}"


def _telegram(telegram_id: int):
    return SimpleNamespace(
        id=telegram_id,
        username="student",
        first_name="Student",
        last_name=None,
        language_code="en",
        is_bot=False,
    )


async def _confirm(session, code: str, telegram_id: int) -> str:
    callback = SimpleNamespace(
        data=f"tglink:y:{code}",
        from_user=_telegram(telegram_id),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )
    await telegram_link.handle_link_choice(callback, session)
    callback.answer.assert_awaited_once()
    return callback.message.edit_text.await_args.args[0]


async def _code(redis, uid: str, email: str | None = None) -> str:
    return await create_link_code(redis, issuer=ISSUER, subject=uid, email=email)


async def _identity_owner(session, uid: str) -> int | None:
    return await session.scalar(
        select(UserIdentity.user_id).where(
            UserIdentity.provider_issuer == ISSUER,
            UserIdentity.provider_subject == uid,
        )
    )


async def _user_count(session) -> int:
    return await session.scalar(select(func.count()).select_from(User))


async def _provision(session, uid: str) -> User:
    return await require_flutter_user(authorization=_bearer(uid), session=session)


@pytest.mark.anyio
async def test_link_attaches_a_numer_user_without_events_row(db_session, redis):
    async with db_session() as session:
        code = await _code(redis, "uid-fresh", "fresh@nu.edu.kz")

        text = await _confirm(session, code, 81001)

        telegram_user = await session.scalar(
            select(User).where(User.telegram_id == 81001)
        )
        assert text == "Linked. Your events now show in NUmer."
        assert await _identity_owner(session, "uid-fresh") == telegram_user.id
        assert telegram_user.email is None
        assert telegram_user.role == "user"
        assert (await _provision(session, "uid-fresh")).id == telegram_user.id


@pytest.mark.anyio
async def test_link_moves_identity_of_an_empty_provisioned_user(
    db_session, make_user, redis
):
    async with db_session() as session:
        telegram_user = await make_user(session, telegram_id=81002)
        provisioned = await _provision(session, "uid-move")
        provisioned_id = provisioned.id
        link = await create_telegram_link(user=provisioned)
        assert link.url.startswith("https://t.me/events_test_bot?start=link_")
        code = link.url.rpartition("start=link_")[2]

        text = await _confirm(session, code, 81002)

        assert text == "Linked. Your events now show in NUmer."
        assert await _identity_owner(session, "uid-move") == telegram_user.id
        session.expire_all()
        assert await session.get(User, provisioned_id) is None
        assert (await _provision(session, "uid-move")).id == telegram_user.id


@pytest.mark.anyio
async def test_absorbed_moderator_keeps_their_moderation_history(
    db_session, make_user, make_category, make_event, redis
):
    async with db_session() as session:
        creator = await make_user(session, telegram_id=81020)
        telegram_user = await make_user(session, telegram_id=81021)
        telegram_user_id = telegram_user.id
        moderator = await require_flutter_user(
            authorization=_bearer("uid-moderator", numer_roles=["events:admin"]),
            session=session,
        )
        moderator_id = moderator.id
        event = await make_event(session, creator, await make_category(session))
        event_id = event.id
        await update_event_status(session, event_id, EventStatus.APPROVED, moderator)

        text = await _confirm(session, await _code(redis, "uid-moderator"), 81021)

        assert text == "Linked. Your events now show in NUmer."
        session.expire_all()
        assert await session.get(User, moderator_id) is None
        approved_by = await session.scalar(
            select(Event.approved_by_user_id).where(Event.id == event_id)
        )
        approval_actor = await session.scalar(
            select(ModerationLog.actor_user_id).where(
                ModerationLog.event_id == event_id,
                ModerationLog.action == "approved",
            )
        )
        assert approved_by == telegram_user_id
        assert approval_actor == telegram_user_id
        stored = await session.get(User, telegram_user_id)
        assert stored.role == "user"


@pytest.mark.anyio
async def test_replayed_code_is_expired_and_changes_nothing(
    db_session, make_user, redis
):
    async with db_session() as session:
        first = await make_user(session, telegram_id=81003)
        await make_user(session, telegram_id=81004)
        code = await _code(redis, "uid-replay")
        assert await _confirm(session, code, 81003) == (
            "Linked. Your events now show in NUmer."
        )
        users_before = await _user_count(session)

        text = await _confirm(session, code, 81004)

        assert text == "This link has expired. Open NUmer and try again."
        assert await _identity_owner(session, "uid-replay") == first.id
        assert await _user_count(session) == users_before


@pytest.mark.anyio
async def test_expired_code_is_expired(db_session, redis):
    async with db_session() as session:
        code = await _code(redis, "uid-expired")
        await redis.delete(f"telegram_link:{code}")
        users_before = await _user_count(session)

        text = await _confirm(session, code, 81005)

        assert text == "This link has expired. Open NUmer and try again."
        assert await _identity_owner(session, "uid-expired") is None
        assert await _user_count(session) == users_before


@pytest.mark.anyio
async def test_telegram_account_linked_to_another_numer_account_is_taken(
    db_session, make_user, redis
):
    async with db_session() as session:
        telegram_user = await make_user(session, telegram_id=81006)
        await _confirm(session, await _code(redis, "uid-first"), 81006)

        text = await _confirm(session, await _code(redis, "uid-second"), 81006)

        assert text == (
            "This Telegram account is already linked to another NUmer account."
        )
        assert await _identity_owner(session, "uid-first") == telegram_user.id
        assert await _identity_owner(session, "uid-second") is None


@pytest.mark.anyio
async def test_numer_account_held_by_another_telegram_account_is_taken(
    db_session, make_user, redis
):
    async with db_session() as session:
        holder = await make_user(session, telegram_id=81007)
        await make_user(session, telegram_id=81008)
        await _confirm(session, await _code(redis, "uid-held"), 81007)

        text = await _confirm(session, await _code(redis, "uid-held"), 81008)

        assert text == (
            "This Telegram account is already linked to another NUmer account."
        )
        assert await _identity_owner(session, "uid-held") == holder.id


@pytest.mark.anyio
async def test_second_confirm_by_the_same_account_is_already_linked(
    db_session, make_user, redis
):
    async with db_session() as session:
        await make_user(session, telegram_id=81009)
        await _confirm(session, await _code(redis, "uid-again"), 81009)

        text = await _confirm(session, await _code(redis, "uid-again"), 81009)

        assert text == "This Telegram account is already linked to this NUmer account."


SOON = datetime.now(UTC) + timedelta(days=1)
CONTENT_ROWS = {
    "favorite": lambda h, low, high, e: Favorite(user_id=h.id, event_id=e.id),
    "reminder": lambda h, low, high, e: Reminder(
        user_id=h.id,
        event_id=e.id,
        remind_at=SOON,
        offset_minutes=60,
        reminder_type="before",
    ),
    "rating": lambda h, low, high, e: Rating(user_id=h.id, event_id=e.id, score=5),
    "comment": lambda h, low, high, e: Comment(
        user_id=h.id, event_id=e.id, content="x"
    ),
    "friendship_user": lambda h, low, high, e: Friendship(
        user_id=h.id, friend_user_id=high.id
    ),
    "friendship_friend": lambda h, low, high, e: Friendship(
        user_id=low.id, friend_user_id=h.id
    ),
    "friend_request_requester": lambda h, low, high, e: FriendRequest(
        requester_id=h.id, recipient_id=low.id, expires_at=SOON
    ),
    "friend_request_recipient": lambda h, low, high, e: FriendRequest(
        requester_id=low.id, recipient_id=h.id, expires_at=SOON
    ),
    "friend_invite": lambda h, low, high, e: FriendInvite(
        owner_id=h.id, token_hash="f" * 64, expires_at=SOON
    ),
}


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["event", *CONTENT_ROWS])
async def test_provisioned_user_with_content_is_never_merged(
    db_session, make_user, make_category, make_event, redis, kind
):
    async with db_session() as session:
        low = await make_user(session, telegram_id=81010)
        telegram_user = await make_user(session, telegram_id=81011)
        holder = await _provision(session, f"uid-content-{kind}")
        holder_id = holder.id
        high = await make_user(session, telegram_id=81012)
        category = await make_category(session)
        creator = holder if kind == "event" else low
        event = await make_event(session, creator, category)
        if kind != "event":
            session.add(CONTENT_ROWS[kind](holder, low, high, event))
        await session.flush()
        users_before = await _user_count(session)

        text = await _confirm(session, await _code(redis, f"uid-content-{kind}"), 81011)

        assert text == (
            "This NUmer account already has its own events, favourites or comments "
            "here, so it was not linked. Your Telegram account is unchanged."
        )
        assert await _identity_owner(session, f"uid-content-{kind}") == holder_id
        assert await _user_count(session) == users_before
        telegram_user_id = telegram_user.id
        session.expire_all()
        assert (await session.get(User, holder_id)).telegram_id == -holder_id
        stored = await session.get(User, telegram_user_id)
        assert stored.telegram_id == 81011
        assert (
            await session.scalar(
                select(func.count())
                .select_from(UserIdentity)
                .where(UserIdentity.user_id == telegram_user_id)
            )
            == 0
        )


@pytest.mark.anyio
async def test_password_account_is_never_absorbed(db_session, make_user, redis):
    async with db_session() as session:
        await make_user(session, telegram_id=81013)
        holder = await _provision(session, "uid-password")
        holder.password_hash = "hash"
        await session.flush()

        text = await _confirm(session, await _code(redis, "uid-password"), 81013)

        assert text.startswith("This NUmer account already has its own events")
        assert await _identity_owner(session, "uid-password") == holder.id


@pytest.mark.anyio
async def test_linked_telegram_admin_still_needs_the_claim(
    db_session, make_user, redis
):
    async with db_session() as session:
        admin = await make_user(session, telegram_id=81014, role="admin")
        await _confirm(session, await _code(redis, "uid-coordinator"), 81014)

        user = await require_flutter_user(
            authorization=_bearer("uid-coordinator"), session=session
        )

        assert user.id == admin.id
        with pytest.raises(HTTPException) as denied:
            await require_flutter_admin(user=user)
        assert denied.value.status_code == 403
        profile = await session_profile(user=user)
        assert profile.role == "user"
        assert profile.telegram_linked is True
        assert await session.scalar(select(User.role).where(User.id == admin.id)) == (
            "admin"
        )
