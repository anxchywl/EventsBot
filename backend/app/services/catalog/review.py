from __future__ import annotations

import html
import zlib
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.localization import t, telegram_language
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.event_notice import EventNotice
from app.models.user import User
from app.services.telegram.event_cards import (
    PHOTO_CAPTION_LIMIT,
    escape_and_fit_description,
)
from app.services.catalog.events import event_is_deleted

REVIEW = "review"
CALLBACK_PREFIX = "review:"
APPROVE, CHANGES, REJECT = "approve", "changes", "reject"
WAITING_STATUSES = {EventStatus.PENDING.value, EventStatus.RESUBMITTED.value}
EXTRA_LIMIT = 150

# the role lives in the numer token, telegram has none, so the bot trusts it this long
MODERATOR_LEASE = timedelta(days=14)
LEASE_RENEWAL = timedelta(days=1)


# called with every request of a numer user, true when the row changed
def remember_moderator(user: User, is_moderator: bool) -> bool:
    now = datetime.now(UTC)
    until = user.moderates_until
    if not is_moderator:
        user.moderates_until = None
        return until is not None
    if until is not None and until - now > MODERATOR_LEASE - LEASE_RENEWAL:
        return False
    user.moderates_until = now + MODERATOR_LEASE
    return True


def moderates() -> ColumnElement[bool]:
    return or_(
        and_(User.role == "admin", User.miniapp_logged_out_at.is_(None)),
        User.moderates_until > datetime.now(UTC),
        User.telegram_id.in_(get_settings().admin_ids),
    )


async def find_moderator(session: AsyncSession, telegram_id: int) -> User | None:
    return await session.scalar(
        select(User).where(
            User.telegram_id == telegram_id, User.is_blocked.is_(False), moderates()
        )
    )


async def ask_moderators(session: AsyncSession, event: Event) -> None:
    people = await session.scalars(
        select(User.id).where(
            User.telegram_id > 0, User.is_blocked.is_(False), moderates()
        )
    )
    rows = [
        {"user_id": user_id, "event_id": event.id, "kind": REVIEW} for user_id in people
    ]
    if not rows:
        return
    fresh = {"kind": REVIEW, "attempts": 0, "next_attempt_at": None}
    await session.execute(
        insert(EventNotice)
        .values(rows)
        .on_conflict_do_update(index_elements=["user_id", "event_id"], set_=fresh)
    )


def is_waiting(event: Event) -> bool:
    return event.status in WAITING_STATUSES and not event_is_deleted(event)


def _short(value: str) -> str:
    text = " ".join(value.split())
    if len(text) > EXTRA_LIMIT:
        text = f"{text[: EXTRA_LIMIT - 1]}…"
    return html.escape(text)


def review_text(event: Event, language: str) -> str:
    heading = "review.update" if event.parent_event_id else "review.new"
    when = f"{event.event_date:%d.%m.%Y} {event.event_time:%H:%M}"
    if event.event_end_time:
        when += f"–{event.event_end_time:%H:%M}"
    details = [
        when,
        html.escape(event.location),
        html.escape(event.organizer_name),
        html.escape(event.category.name),
    ]
    if event.it_equipment:
        details.append(
            f"{t('review.equipment', language)}: {_short(event.it_equipment)}"
        )
    if event.materials:
        details.append(f"{t('review.materials', language)}: {_short(event.materials)}")
    if event.registration_url:
        url = html.escape(event.registration_url, quote=True)
        details.append(f'<a href="{url}">{t("review.registration", language)}</a>')

    def render(description: str) -> str:
        return "\n".join(
            [
                t(heading, language),
                f"<b>{html.escape(event.title)}</b>",
                "",
                *details,
                "",
                description,
            ]
        )

    return render(escape_and_fit_description(event.description, render))


# changes with what the card shows, a button decides only about what was seen
def review_stamp(event: Event) -> str:
    seen = f"{review_text(event, 'en')}|{event.description}|{event.it_equipment}"
    seen += f"|{event.materials}|{event.registration_url}|{event.poster_file_id}"
    return f"{zlib.crc32(seen.encode()):08x}"


def review_keyboard(event: Event, language: str) -> InlineKeyboardMarkup:
    def button(action: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(
            text=t(f"review.{action}", language),
            callback_data=f"{CALLBACK_PREFIX}{action}:{event.id}:{review_stamp(event)}",
        )

    return InlineKeyboardMarkup(
        inline_keyboard=[[button(APPROVE)], [button(CHANGES), button(REJECT)]]
    )


async def send_review_card(bot: Bot, user: User, event: Event) -> None:
    language = telegram_language(user.language_code)
    text = review_text(event, language)
    keyboard = review_keyboard(event, language)
    if event.poster_file_id and len(text) <= PHOTO_CAPTION_LIMIT:
        await bot.send_photo(
            user.telegram_id,
            event.poster_file_id,
            caption=text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    else:
        await bot.send_message(
            user.telegram_id, text, parse_mode="HTML", reply_markup=keyboard
        )
