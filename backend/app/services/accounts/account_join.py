from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from sqlalchemy import delete, func, or_, select, union, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.analytics import EventAnalytics
from app.models.audit import AuditLog, UserActivityLog
from app.models.chat import Chat
from app.models.club import Club
from app.models.code import EmailVerificationCode
from app.models.comment import Comment
from app.models.enums import ReminderStatus
from app.models.event import Event
from app.models.event_notice import EventNotice
from app.models.favorite import Favorite
from app.models.friend import FriendInvite
from app.models.identity import UserIdentity
from app.models.moderation import ModerationLog
from app.models.password_reset import PasswordResetCode
from app.models.rating import Rating
from app.models.reminder import Reminder
from app.models.user import User
from app.services.accounts.account_join_social import join_social
from app.services.social.going import remind_of_going

MOVED_COLUMNS = (
    Event.creator_user_id,
    Event.approved_by_user_id,
    Favorite.user_id,
    Reminder.user_id,
    EventNotice.user_id,
    Rating.user_id,
    Rating.deleted_by_user_id,
    Comment.user_id,
    Comment.deleted_by_user_id,
    EventAnalytics.user_id,
    ModerationLog.actor_user_id,
    AuditLog.actor_user_id,
    UserActivityLog.user_id,
    User.blocked_by_admin_id,
    Club.owner_user_id,
    Chat.created_by_user_id,
    FriendInvite.owner_id,
    UserIdentity.user_id,
)
# codes in flight belong to the sign-in they were asked for, so they end with the row
DROPPED_COLUMNS = (EmailVerificationCode.user_id, PasswordResetCode.user_id)


class JoinRefusal(StrEnum):
    TWO_NUMER_ACCOUNTS = "two_numer_accounts"
    TWO_PASSWORDS = "two_passwords"  # nosec B105
    ACCOUNT_CHANGED = "account_changed"


async def advisory_lock(session: AsyncSession, key: str) -> None:
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
    )


async def lock_identity(session: AsyncSession, issuer: str, subject: str) -> None:
    await advisory_lock(session, f"firebase:{issuer}:{subject}")


# always taken after the identity locks and before the user rows
async def lock_telegram(session: AsyncSession, telegram_id: int) -> None:
    await advisory_lock(session, f"telegram:{telegram_id}")


# the order by id keeps two joins from waiting for each other
async def lock_users(
    session: AsyncSession, user_ids: Iterable[int | None]
) -> dict[int, User]:
    rows = await session.scalars(
        select(User)
        .where(User.id.in_({user_id for user_id in user_ids if user_id is not None}))
        .order_by(User.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return {user.id: user for user in rows}


async def _issuers(session: AsyncSession, user_id: int) -> set[str]:
    rows = await session.scalars(
        select(UserIdentity.provider_issuer).where(UserIdentity.user_id == user_id)
    )
    return set(rows)


async def join_refusal(
    session: AsyncSession, one: User, other: User
) -> JoinRefusal | None:
    if await _issuers(session, one.id) & await _issuers(session, other.id):
        return JoinRefusal.TWO_NUMER_ACCOUNTS
    if one.has_password and other.has_password:
        return JoinRefusal.TWO_PASSWORDS
    return None


async def _drop_repeated(session: AsyncSession, *, kept: int, dropped: int) -> None:
    for model in (Favorite, EventNotice):
        same = aliased(model)
        await session.execute(
            delete(model).where(
                model.user_id == dropped,
                model.event_id.in_(select(same.event_id).where(same.user_id == kept)),
            )
        )
    reminder = aliased(Reminder)
    await session.execute(
        delete(Reminder).where(
            Reminder.user_id == dropped,
            select(reminder.id)
            .where(
                reminder.user_id == kept,
                reminder.event_id == Reminder.event_id,
                or_(
                    reminder.status == ReminderStatus.SCHEDULED.value,
                    reminder.offset_minutes == Reminder.offset_minutes,
                ),
            )
            .exists(),
        )
    )
    # a rating and a comment are one review, so they are never mixed
    reviewed = (
        await session.scalars(
            union(
                select(Rating.event_id).where(Rating.user_id == kept),
                select(Comment.event_id).where(Comment.user_id == kept),
            )
        )
    ).all()
    for model in (Rating, Comment):
        await session.execute(
            delete(model).where(model.user_id == dropped, model.event_id.in_(reviewed))
        )


async def _move_rows(session: AsyncSession, *, from_id: int, to_id: int) -> None:
    for column in MOVED_COLUMNS:
        await session.execute(
            update(column.class_).where(column == from_id).values({column.key: to_id})
        )
    await session.execute(
        update(AuditLog)
        .where(AuditLog.target_type == "user", AuditLog.target_id == str(from_id))
        .values(target_id=str(to_id))
    )


def _joined_values(survivor: User, absorbed: User) -> dict[str, object]:
    values: dict[str, object] = {}
    if absorbed.is_blocked and not survivor.is_blocked:
        by_admin = absorbed.blocked_by_admin_id
        values |= {
            "is_blocked": True,
            "blocked_reason": absorbed.blocked_reason,
            "blocked_at": absorbed.blocked_at,
            "blocked_by_admin_id": survivor.id if by_admin == absorbed.id else by_admin,
        }
    if absorbed.has_password:
        values |= {
            "email": absorbed.email,
            "password_hash": absorbed.password_hash,
            "nickname": absorbed.nickname,
            "is_verified": True,
            "miniapp_logged_out_at": absorbed.miniapp_logged_out_at,
        }
    if absorbed.telegram_id > 0:
        values["telegram_id"] = absorbed.telegram_id
        values["reminders_from"] = absorbed.reminders_from
    if absorbed.moderates_until is not None:
        values["moderates_until"] = absorbed.moderates_until
    return values


# the caller holds lock_users on both rows, and roles are never joined
async def join_accounts(
    session: AsyncSession, *, survivor: User, absorbed: User
) -> JoinRefusal | None:
    refusal = await join_refusal(session, survivor, absorbed)
    if refusal is not None:
        return refusal
    await session.flush()
    telegram_side, other_side = (
        (absorbed, survivor) if absorbed.telegram_id > 0 else (survivor, absorbed)
    )
    await _drop_repeated(session, kept=telegram_side.id, dropped=other_side.id)
    await join_social(session, from_id=absorbed.id, to_id=survivor.id)
    await _move_rows(session, from_id=absorbed.id, to_id=survivor.id)
    values = _joined_values(survivor, absorbed)
    unlinked_at = survivor.numer_unlinked_at or absorbed.numer_unlinked_at
    is_linked = bool(await _issuers(session, survivor.id))
    values["numer_unlinked_at"] = None if is_linked else unlinked_at
    if absorbed.has_password:
        await session.execute(
            delete(EmailVerificationCode).where(
                EmailVerificationCode.user_id == survivor.id
            )
        )
    # deleted first, its telegram id and email are unique
    await session.execute(delete(User).where(User.id == absorbed.id))
    await session.execute(update(User).where(User.id == survivor.id).values(values))
    if absorbed in session:
        session.expunge(absorbed)
    await session.refresh(survivor)
    await remind_of_going(session, survivor)
    return None


# the account stays whole and gets its telegram back with the next login
async def release_telegram(session: AsyncSession, user: User) -> None:
    user.telegram_id = -user.id
    await session.flush()
