from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import urljoin

from aiogram.types import User as TelegramUser
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.account_event import ProcessedAccountEvent
from app.models.event import Event
from app.models.identity import UserIdentity
from app.models.user import User
from app.services.accounts.account_join import (
    join_accounts,
    join_refusal,
    lock_identity,
    lock_telegram,
    lock_users,
)
from app.services.catalog.events import DELETED_EVENT_MARKER
from app.services.accounts.security import get_unique_nickname
from app.services.accounts.telegram_links import is_public_https_url
from app.services.accounts.users import upsert_user_from_telegram
from app.services.social.going import FROM_NUMER, choose_reminders

LINK_TTL_SECONDS = 600
LINK_KEY_PREFIX = "telegram_link:"
OFFER_KEY_PREFIX = "telegram_offer:"
CODE_PATTERN = re.compile(r"[A-Za-z0-9_-]{22}")
NAME_MAX_LENGTH = 64


@dataclass(frozen=True)
class LinkPayload:
    issuer: str
    subject: str
    email: str | None
    name: str | None = None


class LinkOutcome(StrEnum):
    LINKED = "linked"
    ALREADY_LINKED = "already_linked"
    TELEGRAM_TAKEN = "telegram_taken"
    NUMER_TAKEN = "numer_taken"
    ACCOUNT_DELETED = "account_deleted"


class UnlinkOutcome(StrEnum):
    UNLINKED = "unlinked"
    NOT_LINKED = "not_linked"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class LinkPreview:
    obstacle: LinkOutcome | None
    joined_events: int = 0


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
    name = data.get("name")
    if not isinstance(issuer, str) or not isinstance(subject, str):
        return None
    if email is not None and not isinstance(email, str):
        return None
    return LinkPayload(
        issuer=issuer,
        subject=subject,
        email=email,
        name=name if isinstance(name, str) else None,
    )


# the name is free text of whoever made the link, telegram would turn an address into a link
def plain_name(name: str | None) -> str | None:
    words = re.sub(r"[^\w\s'’-]", "", name or "").split()
    return " ".join(words)[:NAME_MAX_LENGTH].strip() or None


async def create_link_code(
    redis: Any,
    *,
    issuer: str,
    subject: str,
    email: str | None,
    name: str | None = None,
) -> str:
    value = json.dumps(
        {
            "issuer": issuer,
            "subject": subject,
            "email": email,
            "name": plain_name(name),
        }
    )
    return await _store_code(redis, LINK_KEY_PREFIX, value)


async def _store_code(redis: Any, prefix: str, value: str) -> str:
    for _ in range(2):
        code = secrets.token_urlsafe(16)
        if await redis.set(f"{prefix}{code}", value, ex=LINK_TTL_SECONDS, nx=True):
            return code
    raise RuntimeError("could not allocate a telegram link code")


def telegram_name(username: str | None, first_name: str | None) -> str | None:
    return f"@{username}" if username else first_name


async def create_offer_url(redis: Any, user: TelegramUser) -> str | None:
    base = get_settings().miniapp_base_url
    if not base or not is_public_https_url(base) or user.id <= 0 or user.is_bot:
        return None
    value = json.dumps(
        {
            "id": user.id,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "username": user.username,
            "language_code": user.language_code,
        }
    )
    code = await _store_code(redis, OFFER_KEY_PREFIX, value)
    return urljoin(base, f"/numer/{code}")


async def read_offer(redis: Any, code: str, *, consume: bool) -> TelegramUser | None:
    if not CODE_PATTERN.fullmatch(code):
        return None
    key = f"{OFFER_KEY_PREFIX}{code}"
    raw = await redis.getdel(key) if consume else await redis.get(key)
    if raw is None:
        return None
    try:
        user = TelegramUser(is_bot=False, **json.loads(raw))
    except (ValueError, TypeError):
        return None
    return user if user.id > 0 else None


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


async def _identity_of(
    session: AsyncSession, issuer: str, subject: str
) -> UserIdentity | None:
    return await session.scalar(
        select(UserIdentity)
        .where(
            UserIdentity.provider_issuer == issuer,
            UserIdentity.provider_subject == subject,
        )
        .execution_options(populate_existing=True)
    )


async def _user_of_telegram(session: AsyncSession, telegram_id: int) -> User | None:
    return await session.scalar(select(User).where(User.telegram_id == telegram_id))


async def is_account_deleted(session: AsyncSession, subject: str) -> bool:
    # numer uses a stable event id for each deleted uid
    found = await session.scalar(
        select(ProcessedAccountEvent.id).where(
            ProcessedAccountEvent.id == f"deleted_{subject}"
        )
    )
    return found is not None


async def _has_issuer(session: AsyncSession, user_id: int, issuer: str) -> bool:
    found = await session.scalar(
        select(UserIdentity.id)
        .where(
            UserIdentity.user_id == user_id,
            UserIdentity.provider_issuer == issuer,
        )
        .limit(1)
    )
    return found is not None


async def _obstacle(
    session: AsyncSession,
    payload: LinkPayload,
    user: User | None,
    holder: User | None,
) -> LinkOutcome | None:
    if await is_account_deleted(session, payload.subject):
        return LinkOutcome.ACCOUNT_DELETED
    if user is not None and holder is not None and user.id == holder.id:
        return LinkOutcome.ALREADY_LINKED
    if holder is not None and holder.telegram_id > 0:
        return LinkOutcome.NUMER_TAKEN
    if user is None:
        return None
    if await _has_issuer(session, user.id, payload.issuer):
        return LinkOutcome.TELEGRAM_TAKEN
    if holder is None:
        return None
    if await join_refusal(session, user, holder):
        return LinkOutcome.TELEGRAM_TAKEN
    return None


async def _count_events(session: AsyncSession, user_id: int) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(Event)
        .where(
            Event.creator_user_id == user_id,
            Event.parent_event_id.is_(None),
            or_(
                Event.moderation_note.is_(None),
                Event.moderation_note != DELETED_EVENT_MARKER,
            ),
        )
    )
    return int(count or 0)


# what the question in the bot says, the answer checks everything again under locks
async def preview_link(
    session: AsyncSession, *, payload: LinkPayload, telegram_id: int
) -> LinkPreview:
    user = await _user_of_telegram(session, telegram_id)
    identity = await _identity_of(session, payload.issuer, payload.subject)
    holder = await session.get(User, identity.user_id) if identity else None
    obstacle = await _obstacle(session, payload, user, holder)
    if obstacle is not None or holder is None:
        return LinkPreview(obstacle)
    return LinkPreview(None, await _count_events(session, holder.id))


async def link_telegram(
    session: AsyncSession, *, payload: LinkPayload, telegram_user: TelegramUser
) -> LinkOutcome:
    await lock_identity(session, payload.issuer, payload.subject)
    await lock_telegram(session, telegram_user.id)
    identity = await _identity_of(session, payload.issuer, payload.subject)
    known = await _user_of_telegram(session, telegram_user.id)
    holder_id = identity.user_id if identity else None
    users = await lock_users(session, (holder_id, known.id if known else None))
    holder = users[holder_id] if holder_id is not None else None
    obstacle = await _obstacle(session, payload, known, holder)
    if obstacle is not None:
        return obstacle
    user = await upsert_user_from_telegram(session, telegram_user)
    email = holder.email if holder and holder.email else payload.email
    if holder is not None:
        refusal = await join_accounts(session, survivor=user, absorbed=holder)
        if refusal is not None:
            return LinkOutcome.TELEGRAM_TAKEN
    else:
        session.add(
            UserIdentity(
                user_id=user.id,
                provider_issuer=payload.issuer,
                provider_subject=payload.subject,
            )
        )
        user.numer_unlinked_at = None
    user.has_identity = True
    await _linked_profile(session, user, email)
    await session.flush()
    return LinkOutcome.LINKED


async def _linked_profile(session: AsyncSession, user: User, email: str | None) -> None:
    if email and email != user.email:
        taken = await session.scalar(
            select(User.id)
            .where(func.lower(User.email) == email.lower(), User.id != user.id)
            .limit(1)
        )
        if taken is not None:
            email = None
    if user.email != email:
        # a legacy password must never authenticate a different address
        user.password_hash = None
        user.email = email
    if not user.nickname:
        base = (
            email.partition("@")[0]
            if email
            else user.username or user.first_name or "user"
        )
        user.nickname = await get_unique_nickname(session, base)


async def linked_identity(
    session: AsyncSession, telegram_id: int
) -> UserIdentity | None:
    return await session.scalar(
        select(UserIdentity)
        .join(User, User.id == UserIdentity.user_id)
        .where(User.telegram_id == telegram_id)
        .order_by(UserIdentity.id)
        .limit(1)
    )


# everything stays with the numer account, this telegram starts as a new guest
async def unlink_telegram(
    session: AsyncSession, *, issuer: str, subject: str, telegram_id: int
) -> UnlinkOutcome:
    await lock_identity(session, issuer, subject)
    identity = await _identity_of(session, issuer, subject)
    if identity is None:
        return UnlinkOutcome.NOT_LINKED
    user = (await lock_users(session, (identity.user_id,)))[identity.user_id]
    if user.telegram_id != telegram_id:
        return UnlinkOutcome.NOT_LINKED
    # a new guest would leave the block behind
    if user.is_blocked:
        return UnlinkOutcome.BLOCKED
    await choose_reminders(session, user, FROM_NUMER)
    # the id is unique and required, users without telegram take the negated own one
    user.telegram_id = -user.id
    user.username = None
    # the role came with the numer token
    user.moderates_until = None
    await session.flush()
    return UnlinkOutcome.UNLINKED
