import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.config import Settings, get_settings
from app.db.session import get_session
from app.models.account_event import ProcessedAccountEvent
from app.models.analytics import EventAnalytics
from app.models.audit import UserActivityLog
from app.models.comment import Comment
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.favorite import Favorite
from app.models.friend import (
    FriendInvite,
    FriendRequest,
    Friendship,
    PrivacySettings,
)
from app.models.identity import UserIdentity
from app.models.moderation import ModerationLog
from app.models.rating import Rating
from app.models.reminder import Reminder
from app.models.user import User
from app.services.accounts.account_deletion import REMOVED_USER_TELEGRAM_ID
from app.web.main import web_app
from app.web.routers.events import event_cache

PROJECT_ID = "numer-test"
ISSUER = f"https://securetoken.google.com/{PROJECT_ID}"
TEST_SECRET = "account-events-test-secret"
PATH = "/internal/v1/account-events"
SOON = datetime.now(UTC) + timedelta(days=1)


def _signed(uid: str, *, event_type="account.deleted", issuer=ISSUER, event_id=None):
    body = json.dumps(
        {
            "id": event_id or f"deleted_{uid}",
            "type": event_type,
            "issuer": issuer,
            "subject": uid,
            "occurredAt": "2026-11-28T10:00:00.000Z",
        }
    ).encode()
    timestamp = int(time.time())
    digest = hmac.new(
        TEST_SECRET.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return body, f"t={timestamp},v1={digest}"


@pytest.fixture
def client():
    def _bind(session, *, project_id: str = PROJECT_ID) -> httpx.AsyncClient:
        async def _session():
            yield session

        web_app.dependency_overrides[get_session] = _session
        web_app.dependency_overrides[get_settings] = lambda: Settings(
            BOT_TOKEN="123456:test-token",
            FIREBASE_PROJECT_ID=project_id,
            ACCOUNT_EVENTS_SECRET=TEST_SECRET,
        )
        transport = httpx.ASGITransport(app=web_app)
        return httpx.AsyncClient(transport=transport, base_url="http://test")

    yield _bind
    web_app.dependency_overrides.clear()


async def _deliver(http: httpx.AsyncClient, uid: str, **kwargs) -> int:
    body, signature = _signed(uid, **kwargs)
    response = await http.post(
        PATH,
        content=body,
        headers={"content-type": "application/json", "x-numer-signature": signature},
    )
    return response.status_code


async def _identity(session, user: User, uid: str) -> UserIdentity:
    identity = UserIdentity(
        user_id=user.id, provider_issuer=ISSUER, provider_subject=uid
    )
    session.add(identity)
    await session.flush()
    return identity


async def _provisioned(session, make_user, uid: str) -> User:
    user = await make_user(session, telegram_id=0, is_verified=False)
    user.telegram_id = -user.id
    await session.flush()
    await _identity(session, user, uid)
    return user


async def _count(session, model, *where) -> int:
    return await session.scalar(select(func.count()).select_from(model).where(*where))


async def _removed_user_id(session) -> int:
    return await session.scalar(
        select(User.id).where(User.telegram_id == REMOVED_USER_TELEGRAM_ID)
    )


async def _subject_rows(session, uid: str) -> int:
    return await _count(session, UserIdentity, UserIdentity.provider_subject == uid)


@pytest.mark.anyio
async def test_provisioned_user_is_deleted_and_events_stay(
    db_session, client, make_user, make_category, make_event
):
    async with db_session() as session:
        user = await _provisioned(session, make_user, "uid-gone")
        friend = await make_user(session, telegram_id=91001)
        category = await make_category(session)
        approved = EventStatus.APPROVED.value
        first = await make_event(session, user, category, status=approved)
        second = await make_event(
            session, user, category, title="Chess Night", status="archived"
        )
        moderated = await make_event(session, friend, category, status=approved)
        moderated.approved_by_user_id = user.id
        session.add_all(
            [
                Favorite(user_id=user.id, event_id=first.id),
                Reminder(
                    user_id=user.id,
                    event_id=first.id,
                    remind_at=SOON,
                    offset_minutes=60,
                    reminder_type="before",
                ),
                Comment(user_id=user.id, event_id=first.id, content="nice"),
                Rating(user_id=user.id, event_id=first.id, score=5),
                Friendship(
                    user_id=min(user.id, friend.id),
                    friend_user_id=max(user.id, friend.id),
                ),
                EventAnalytics(event_id=first.id, user_id=user.id, action="open"),
                UserActivityLog(user_id=user.id, action="login"),
                FriendRequest(
                    requester_id=user.id, recipient_id=friend.id, expires_at=SOON
                ),
                FriendInvite(owner_id=user.id, token_hash="a" * 64, expires_at=SOON),
                PrivacySettings(user_id=user.id),
                ModerationLog(
                    event_id=moderated.id, actor_user_id=user.id, action="approved"
                ),
            ]
        )
        await session.flush()
        user_id = user.id
        http = client(session)

        assert await _deliver(http, "uid-gone") == 204

        session.expunge_all()
        removed_id = await _removed_user_id(session)
        creators = await session.scalars(
            select(Event.creator_user_id).where(Event.id.in_([first.id, second.id]))
        )
        assert set(creators) == {removed_id}
        assert await session.get(User, user_id) is None
        assert await _subject_rows(session, "uid-gone") == 0
        for model in (Favorite, Reminder, Comment, Rating):
            assert await _count(session, model, model.user_id == user_id) == 0
        assert await _count(session, Friendship) == 0
        assert await _count(session, FriendRequest) == 0
        assert await _count(session, FriendInvite) == 0
        assert await _count(session, PrivacySettings) == 0
        kept = await session.get(Event, moderated.id)
        assert kept.creator_user_id == friend.id
        assert kept.approved_by_user_id is None
        actors = await session.scalars(
            select(ModerationLog.actor_user_id).where(
                ModerationLog.event_id == moderated.id,
                ModerationLog.action == "approved",
            )
        )
        assert list(actors) == [None]
        assert await _count(session, EventAnalytics, EventAnalytics.user_id.is_(None))
        assert await _count(session, UserActivityLog, UserActivityLog.user_id.is_(None))
        processed = await session.get(ProcessedAccountEvent, "deleted_uid-gone")
        assert processed is not None

        event_cache.clear()
        listed = (await http.get("/api/events")).json()
        assert first.public_token in {item["token"] for item in listed}


@pytest.mark.anyio
async def test_linked_telegram_user_loses_only_the_identity(
    db_session, client, make_user, make_category, make_event
):
    async with db_session() as session:
        user = await make_user(session, telegram_id=91002)
        await _identity(session, user, "uid-telegram")
        category = await make_category(session)
        event = await make_event(session, user, category)
        session.add(Favorite(user_id=user.id, event_id=event.id))
        await session.flush()

        assert await _deliver(client(session), "uid-telegram") == 204

        session.expunge_all()
        assert await session.get(User, user.id) is not None
        assert await _subject_rows(session, "uid-telegram") == 0
        assert (
            await session.scalar(
                select(Event.creator_user_id).where(Event.id == event.id)
            )
            == user.id
        )
        assert await _count(session, Favorite, Favorite.user_id == user.id) == 1


@pytest.mark.anyio
async def test_password_account_loses_only_the_identity(
    db_session, client, make_user, make_category, make_event
):
    async with db_session() as session:
        user = await make_user(session, telegram_id=0, password_hash="hashed")
        user.telegram_id = -user.id
        await session.flush()
        await _identity(session, user, "uid-password")
        category = await make_category(session)
        event = await make_event(session, user, category)

        assert await _deliver(client(session), "uid-password") == 204

        session.expunge_all()
        assert await session.get(User, user.id) is not None
        assert await _subject_rows(session, "uid-password") == 0
        assert (
            await session.scalar(
                select(Event.creator_user_id).where(Event.id == event.id)
            )
            == user.id
        )


@pytest.mark.anyio
async def test_logged_out_telegram_user_is_not_taken_for_provisioned(
    db_session, client, make_user
):
    async with db_session() as session:
        # the mini app logout negates the telegram id of a verified user
        user = await make_user(session, telegram_id=-91003)
        await _identity(session, user, "uid-logged-out")

        assert await _deliver(client(session), "uid-logged-out") == 204

        session.expunge_all()
        assert await session.get(User, user.id) is not None
        assert await _subject_rows(session, "uid-logged-out") == 0


@pytest.mark.anyio
async def test_replay_changes_nothing(
    db_session, client, make_user, make_category, make_event
):
    async with db_session() as session:
        await _provisioned(session, make_user, "uid-replay")
        other = await make_user(session, telegram_id=91004)
        category = await make_category(session)
        event = await make_event(session, other, category)
        http = client(session)

        assert await _deliver(http, "uid-replay") == 204
        session.add(Favorite(user_id=other.id, event_id=event.id))
        # a new account under the same subject, as a still-valid id token would make
        await _provisioned(session, make_user, "uid-replay")
        users = await _count(session, User)

        assert await _deliver(http, "uid-replay") == 204

        assert await _count(session, Favorite, Favorite.user_id == other.id) == 1
        assert await _count(session, User) == users
        assert await _subject_rows(session, "uid-replay") == 1


@pytest.mark.anyio
async def test_unknown_subject_is_acknowledged(db_session, client):
    async with db_session() as session:
        users = await _count(session, User)

        assert await _deliver(client(session), "uid-unknown") == 204

        assert await _count(session, User) == users
        assert await session.get(ProcessedAccountEvent, "deleted_uid-unknown")


@pytest.mark.anyio
async def test_disabled_event_preserves_identity(db_session, client, make_user):
    async with db_session() as session:
        user = await _provisioned(session, make_user, "uid-kept")

        assert (
            await _deliver(
                client(session),
                "uid-kept",
                event_type="account.disabled",
                event_id="disabled_uid-kept",
            )
            == 204
        )

        session.expunge_all()
        assert await session.get(User, user.id) is not None
        assert await _subject_rows(session, "uid-kept") == 1


@pytest.mark.anyio
async def test_deletion_retries_after_issuer_is_corrected(
    db_session, client, make_user
):
    uid = "uid-retry"
    async with db_session() as session:
        user = await _provisioned(session, make_user, uid)

        async with client(session, project_id="numer-other") as http:
            assert await _deliver(http, uid) == 503
        assert await session.get(ProcessedAccountEvent, f"deleted_{uid}") is None
        assert await _subject_rows(session, uid) == 1

        async with client(session) as http:
            assert await _deliver(http, uid) == 204
        assert await session.get(ProcessedAccountEvent, f"deleted_{uid}") is not None
        assert await session.get(User, user.id) is None
        assert await _subject_rows(session, uid) == 0


@pytest.mark.anyio
async def test_removed_user_row_exists_once(db_session):
    async with db_session() as session:
        removed = (
            await session.scalars(
                select(User).where(User.telegram_id == REMOVED_USER_TELEGRAM_ID)
            )
        ).all()
        assert len(removed) == 1
        assert removed[0].first_name == "Removed user"
        assert removed[0].role == "user"
        assert removed[0].is_blocked is True
        assert removed[0].is_verified is False
