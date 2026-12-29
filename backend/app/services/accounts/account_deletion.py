from __future__ import annotations

from dataclasses import dataclass

from numer_identity import AccountEvent
from sqlalchemy import and_, delete, not_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account_event import ProcessedAccountEvent
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.identity import UserIdentity
from app.models.user import User
from app.services.telegram.event_sync import (
    acquire_event_lock,
    capture_event_snapshot,
    enqueue_event_sync,
)
from app.services.accounts.account_join import lock_identity

REMOVED_USER_TELEGRAM_ID = -(2**62)
ACCOUNT_DELETED = "account.deleted"
FIREBASE_ISSUER_PREFIX = "https://securetoken.google.com/"


@dataclass(frozen=True)
class FormerLink:
    telegram_id: int
    language_code: str | None


class RemovedUserMissing(RuntimeError):
    pass


def firebase_issuer(project_id: str | None) -> str:
    project = (project_id or "").strip()
    return f"{FIREBASE_ISSUER_PREFIX}{project}" if project else ""


async def is_processed(session: AsyncSession, event_id: str) -> bool:
    found = await session.scalar(
        select(ProcessedAccountEvent.id).where(ProcessedAccountEvent.id == event_id)
    )
    return found is not None


# only an account the bridge created for this identity is numer-only data
def _provisioned_by_bridge(user: User) -> bool:
    return user.telegram_id == -user.id and user.password_hash is None


async def _removed_user_id(session: AsyncSession) -> int:
    removed_id = await session.scalar(
        select(User.id).where(User.telegram_id == REMOVED_USER_TELEGRAM_ID)
    )
    if removed_id is None:
        raise RemovedUserMissing("removed user row is missing")
    return removed_id


# events the public has seen stay, anything still in moderation goes with the account
def _published():
    return and_(
        Event.parent_event_id.is_(None),
        or_(
            Event.status.in_((EventStatus.APPROVED.value, EventStatus.ARCHIVED.value)),
            and_(
                Event.status == EventStatus.CANCELLED.value,
                Event.approved_at.is_not(None),
            ),
        ),
    )


async def _delete_submissions(session: AsyncSession, user_id: int) -> None:
    event_ids = await session.scalars(
        select(Event.id)
        .where(Event.creator_user_id == user_id, not_(_published()))
        # drafts first, so a parent's cascade never takes one before its snapshot
        .order_by(Event.parent_event_id.is_(None), Event.id)
    )
    for event_id in event_ids.all():
        await acquire_event_lock(session, event_id)
        snapshot = await capture_event_snapshot(session, event_id)
        await session.execute(delete(Event).where(Event.id == event_id))
        # the sync worker removes the moderator cards and cover of a missing event
        await enqueue_event_sync(
            session, event_id=event_id, operation="deleted", snapshot=snapshot
        )


async def _delete_account(
    session: AsyncSession, issuer: str, subject: str
) -> FormerLink | None:
    await lock_identity(session, issuer, subject)
    identity = await session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider_issuer == issuer,
            UserIdentity.provider_subject == subject,
        )
    )
    if identity is None:
        return None
    user = await session.get(User, identity.user_id)
    if user is None or not _provisioned_by_bridge(user):
        await session.execute(
            delete(UserIdentity).where(UserIdentity.id == identity.id)
        )
        if user is None or user.telegram_id <= 0:
            return None
        user.has_identity = False
        user.moderates_until = None
        return FormerLink(user.telegram_id, user.language_code)
    removed_id = await _removed_user_id(session)
    await _delete_submissions(session, user.id)
    await session.execute(
        update(Event)
        .where(Event.creator_user_id == user.id)
        .values(creator_user_id=removed_id)
    )
    await session.execute(delete(User).where(User.id == user.id))
    return None


async def _record_processed(session: AsyncSession, event_id: str) -> None:
    # a concurrent delivery of the same event may have stored it first
    await session.execute(
        insert(ProcessedAccountEvent)
        .values(id=event_id)
        .on_conflict_do_nothing(index_elements=[ProcessedAccountEvent.id])
    )


async def apply_account_deletion(
    session: AsyncSession, *, event_id: str, issuer: str, subject: str
) -> FormerLink | None:
    former = await _delete_account(session, issuer, subject)
    await _record_processed(session, event_id)
    return former


async def handle_account_event(
    session: AsyncSession, event: AccountEvent
) -> FormerLink | None:
    if event.type == ACCOUNT_DELETED:
        return await apply_account_deletion(
            session, event_id=event.id, issuer=event.issuer, subject=event.subject
        )
    await _record_processed(session, event.id)
    return None
