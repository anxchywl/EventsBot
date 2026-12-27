import hashlib
import hmac
import json
import os
import time
from datetime import UTC, date, datetime
from datetime import time as clock
from unittest.mock import patch

import httpx
import pytest
from aiogram.types import User as TelegramUser
from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import Settings, get_settings
from app.db.session import get_session
from app.models.account_event import ProcessedAccountEvent
from app.models.enums import EventStatus
from app.models.event import Event, EventCategory
from app.models.event_sync import EventSyncJob
from app.models.identity import UserIdentity
from app.models.user import User
from app.services.accounts import account_deletion
from app.services.accounts.account_deletion import REMOVED_USER_TELEGRAM_ID
from app.services.accounts.telegram_account_links import (
    LinkOutcome,
    LinkPayload,
    link_telegram,
)
from app.web.main import web_app

PROJECT_ID = "numer-test"
ISSUER = f"https://securetoken.google.com/{PROJECT_ID}"
TEST_SECRET = "account-events-test-secret"
PATH = "/internal/v1/account-events"
KEPT = ("approved", "archived", "cancelled_after_approval")
DELETED = ("pending", "rejected", "needs_changes", "resubmitted", "cancelled", "draft")


def _signed(uid: str) -> tuple[bytes, str]:
    body = json.dumps(
        {
            "id": f"deleted_{uid}",
            "type": "account.deleted",
            "issuer": ISSUER,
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
def deliver():
    async def _deliver(session_factory, uid: str) -> int:
        async def _session():
            async with session_factory() as session:
                yield session

        web_app.dependency_overrides[get_session] = _session
        web_app.dependency_overrides[get_settings] = lambda: Settings(
            BOT_TOKEN="123456:test-token",
            FIREBASE_PROJECT_ID=PROJECT_ID,
            ACCOUNT_EVENTS_SECRET=TEST_SECRET,
        )
        body, signature = _signed(uid)
        transport = httpx.ASGITransport(app=web_app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            response = await http.post(
                PATH,
                content=body,
                headers={
                    "content-type": "application/json",
                    "x-numer-signature": signature,
                },
            )
        return response.status_code

    yield _deliver
    web_app.dependency_overrides.clear()


async def _provisioned(session, uid: str) -> User:
    user = User(telegram_id=0, role="user", first_name="Numer")
    session.add(user)
    await session.flush()
    user.telegram_id = -user.id
    session.add(
        UserIdentity(user_id=user.id, provider_issuer=ISSUER, provider_subject=uid)
    )
    await session.flush()
    return user


def _event(creator: User, category: EventCategory, kind: str, parent=None) -> Event:
    statuses = {"draft": "pending", "cancelled_after_approval": "cancelled"}
    event = Event(
        creator_user_id=creator.id,
        category_id=category.id,
        title=kind,
        description="x",
        event_date=date(2099, 5, 1),
        event_time=clock(18, 0),
        location="Hall",
        organizer_name="Club",
        status=statuses.get(kind, kind),
        parent_event_id=parent.id if parent else None,
    )
    if kind == "cancelled_after_approval":
        event.approved_at = datetime.now(UTC)
    return event


@pytest.mark.anyio
async def test_unpublished_submissions_are_deleted_and_published_stay(
    db_session, deliver, make_category
):
    async with db_session() as session:
        user = await _provisioned(session, "uid-submissions")
        category = await make_category(session)
        events = {kind: _event(user, category, kind) for kind in KEPT}
        session.add_all(events.values())
        await session.flush()
        for kind in DELETED[:-1]:
            events[kind] = _event(user, category, kind)
        events["draft"] = _event(user, category, "draft", parent=events["approved"])
        session.add_all(events.values())
        await session.flush()
        ids = {kind: event.id for kind, event in events.items()}

        assert await deliver(lambda: _shared(session), "uid-submissions") == 204

        session.expunge_all()
        removed_id = await session.scalar(
            select(User.id).where(User.telegram_id == REMOVED_USER_TELEGRAM_ID)
        )
        rows = dict(
            (
                await session.execute(
                    select(Event.id, Event.creator_user_id).where(
                        Event.id.in_(ids.values())
                    )
                )
            ).all()
        )
        assert rows == {ids[kind]: removed_id for kind in KEPT}
        jobs = await session.scalars(
            select(EventSyncJob.event_id).where(
                EventSyncJob.operation == "deleted",
                EventSyncJob.event_id.in_(ids.values()),
            )
        )
        assert set(jobs) == {ids[kind] for kind in DELETED}


class _shared:
    # keeps the test's rollback session open after the request ends
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


@pytest.mark.anyio
async def test_failure_after_moving_events_answers_500_and_commits_nothing(deliver):
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)
    real_delete = account_deletion.delete

    def failing_delete(target):
        if target is User:
            raise RuntimeError("simulated failure")
        return real_delete(target)

    async with AsyncSession(engine, expire_on_commit=False) as session:
        user = await _provisioned(session, "uid-rollback")
        category = EventCategory(name="Rollback", slug="rollback-test")
        session.add(category)
        await session.flush()
        approved = _event(user, category, "approved")
        pending = _event(user, category, "pending")
        session.add_all([approved, pending])
        await session.commit()
    try:
        with patch.object(account_deletion, "delete", side_effect=failing_delete):
            status = await deliver(
                lambda: AsyncSession(engine, expire_on_commit=False), "uid-rollback"
            )
        assert status == 500

        async with AsyncSession(engine) as session:
            assert await session.get(User, user.id) is not None
            creators = await session.scalars(
                select(Event.creator_user_id).where(
                    Event.id.in_([approved.id, pending.id])
                )
            )
            assert list(creators) == [user.id, user.id]
            assert (
                await session.get(ProcessedAccountEvent, "deleted_uid-rollback") is None
            )
            jobs = await session.scalar(
                select(func.count())
                .select_from(EventSyncJob)
                .where(EventSyncJob.event_id == pending.id)
            )
            assert jobs == 0
    finally:
        async with AsyncSession(engine) as session:
            await session.execute(
                sql_delete(Event).where(Event.category_id == category.id)
            )
            await session.execute(
                sql_delete(EventCategory).where(EventCategory.id == category.id)
            )
            await session.execute(sql_delete(User).where(User.id == user.id))
            await session.commit()
        await engine.dispose()


@pytest.mark.anyio
async def test_link_code_for_a_deleted_account_attaches_nothing(db_session, make_user):
    async with db_session() as session:
        await make_user(session, telegram_id=92001)
        session.add(ProcessedAccountEvent(id="deleted_uid-dead"))
        await session.flush()
        payload = LinkPayload(issuer=ISSUER, subject="uid-dead", email=None)

        outcome = await link_telegram(
            session,
            payload=payload,
            telegram_user=TelegramUser(id=92001, is_bot=False, first_name="A"),
        )

        assert outcome == LinkOutcome.ACCOUNT_DELETED
        identities = await session.scalar(
            select(func.count())
            .select_from(UserIdentity)
            .where(UserIdentity.provider_subject == "uid-dead")
        )
        assert identities == 0


@pytest.mark.anyio
async def test_offline_restore_replays_account_deletions_idempotently(db_session):
    from app.services.accounts.restore_account_deletions import replay_deletions

    async with db_session() as session:
        account = await _provisioned(session, "recovery-user")
        account_id = account.id

        await replay_deletions(session, ISSUER, ["deleted_recovery-user"])
        await replay_deletions(session, ISSUER, ["deleted_recovery-user"])
        session.expire_all()

        assert await session.get(User, account_id) is None
        assert (
            await session.get(ProcessedAccountEvent, "deleted_recovery-user")
            is not None
        )
