from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account_event import ProcessedAccountEvent
from app.models.audit import AuditLog
from app.models.chat import Chat
from app.models.club import Club
from app.models.comment import Comment
from app.models.event import Event
from app.models.favorite import Favorite
from app.models.friend import FriendInvite, FriendRequest, Friendship
from app.models.identity import UserIdentity
from app.models.moderation import ModerationLog
from app.models.rating import Rating
from app.models.reminder import Reminder
from app.models.user import User

LINK_TTL_SECONDS = 600
LINK_KEY_PREFIX = "telegram_link:"

# attribution columns that would be nulled when the absorbed user is deleted
HISTORY_COLUMNS = (
    Event.approved_by_user_id,
    ModerationLog.actor_user_id,
    Comment.deleted_by_user_id,
    Rating.deleted_by_user_id,
    AuditLog.actor_user_id,
    User.blocked_by_admin_id,
    Club.owner_user_id,
    Chat.created_by_user_id,
)


@dataclass(frozen=True)
class LinkPayload:
    issuer: str
    subject: str
    email: str | None


class LinkOutcome(StrEnum):
    LINKED = "linked"
    ALREADY_LINKED = "already_linked"
    TAKEN = "taken"
    CONTENT_CONFLICT = "content_conflict"
    ACCOUNT_DELETED = "account_deleted"


async def advisory_lock(session: AsyncSession, key: str) -> None:
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
    )


def _link_key(code: str) -> str:
    return f"{LINK_KEY_PREFIX}{code}"


def _parse_payload(raw: Any) -> LinkPayload | None:
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    issuer = data.get("issuer")
    subject = data.get("subject")
    email = data.get("email")
    if not isinstance(issuer, str) or not isinstance(subject, str):
        return None
    if email is not None and not isinstance(email, str):
        return None
    return LinkPayload(issuer=issuer, subject=subject, email=email)


async def create_link_code(
    redis: Any, *, issuer: str, subject: str, email: str | None
) -> str:
    value = json.dumps({"issuer": issuer, "subject": subject, "email": email})
    for _ in range(2):
        code = secrets.token_urlsafe(16)
        if await redis.set(_link_key(code), value, ex=LINK_TTL_SECONDS, nx=True):
            return code
    raise RuntimeError("could not allocate a telegram link code")


async def peek_link(redis: Any, code: str) -> LinkPayload | None:
    return _parse_payload(await redis.get(_link_key(code)))


async def take_link(redis: Any, code: str) -> LinkPayload | None:
    return _parse_payload(await redis.getdel(_link_key(code)))


def mask_email(email: str | None) -> str | None:
    if not email:
        return None
    local, _, domain = email.rpartition("@")
    if not local or not domain:
        return None
    return f"{local[0]}***@{domain}"


async def has_content(session: AsyncSession, user_id: int) -> bool:
    checks = (
        exists().where(Event.creator_user_id == user_id),
        exists().where(Favorite.user_id == user_id),
        exists().where(Reminder.user_id == user_id),
        exists().where(Rating.user_id == user_id),
        exists().where(Comment.user_id == user_id),
        exists().where(
            or_(Friendship.user_id == user_id, Friendship.friend_user_id == user_id)
        ),
        exists().where(
            or_(
                FriendRequest.requester_id == user_id,
                FriendRequest.recipient_id == user_id,
            )
        ),
        exists().where(FriendInvite.owner_id == user_id),
    )
    return bool(await session.scalar(select(or_(*checks))))


async def _identity_of(
    session: AsyncSession, payload: LinkPayload
) -> UserIdentity | None:
    return await session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider_issuer == payload.issuer,
            UserIdentity.provider_subject == payload.subject,
        )
    )


async def _has_issuer(session: AsyncSession, user_id: int, issuer: str) -> bool:
    found = await session.scalar(
        select(UserIdentity.id).where(
            UserIdentity.user_id == user_id,
            UserIdentity.provider_issuer == issuer,
        )
    )
    return found is not None


async def _can_absorb(session: AsyncSession, holder: User) -> bool:
    # a password account is a native login, not a throwaway firebase provision
    if holder.password_hash is not None:
        return False
    return not await has_content(session, holder.id)


async def _move_history(session: AsyncSession, from_id: int, to_id: int) -> None:
    for column in HISTORY_COLUMNS:
        await session.execute(
            update(column.class_).where(column == from_id).values({column.key: to_id})
        )


async def _account_deleted(session: AsyncSession, subject: str) -> bool:
    # numer names the deletion event of a uid deleted_<uid>, see account_deletion
    found = await session.scalar(
        select(ProcessedAccountEvent.id).where(
            ProcessedAccountEvent.id == f"deleted_{subject}"
        )
    )
    return found is not None


async def attach_identity(
    session: AsyncSession, *, telegram_user: User, payload: LinkPayload
) -> LinkOutcome:
    await advisory_lock(session, f"firebase:{payload.issuer}:{payload.subject}")
    await advisory_lock(session, f"telegram-link:{telegram_user.id}")
    if await _account_deleted(session, payload.subject):
        return LinkOutcome.ACCOUNT_DELETED
    identity = await _identity_of(session, payload)
    if identity is not None and identity.user_id == telegram_user.id:
        return LinkOutcome.ALREADY_LINKED
    if await _has_issuer(session, telegram_user.id, payload.issuer):
        return LinkOutcome.TAKEN
    if identity is None:
        session.add(
            UserIdentity(
                user_id=telegram_user.id,
                provider_issuer=payload.issuer,
                provider_subject=payload.subject,
            )
        )
        await session.flush()
        return LinkOutcome.LINKED
    holder = await session.get(User, identity.user_id)
    if holder is not None and holder.telegram_id > 0:
        return LinkOutcome.TAKEN
    if holder is None or not await _can_absorb(session, holder):
        return LinkOutcome.CONTENT_CONFLICT
    identity.user_id = telegram_user.id
    await session.flush()
    await _move_history(session, holder.id, telegram_user.id)
    await session.execute(delete(User).where(User.id == holder.id))
    return LinkOutcome.LINKED
