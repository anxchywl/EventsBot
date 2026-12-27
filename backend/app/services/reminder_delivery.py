from __future__ import annotations

import asyncio
import html
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.localization import t, telegram_language
from app.models.enums import EventStatus, ReminderStatus
from app.models.event import Event
from app.models.event_notice import EventNotice
from app.models.reminder import Reminder
from app.models.user import User
from app.services.telegram.event_cards import build_event_page_keyboard
from app.services import heartbeat
from app.services.social.going import CANCELLED, FROM_NUMER, MOVED, choose_reminders
from app.services.catalog.review import (
    REVIEW,
    find_moderator,
    is_waiting,
    send_review_card,
)
from app.services.reminders import event_start, get_due_reminders
from app.services.telegram.telegram_delivery import (
    call_with_telegram_backoff,
    pause_between_telegram_deliveries,
)

logger = logging.getLogger(__name__)

POLL_SECONDS = 60.0
FIRST_RETRY = timedelta(minutes=1)
LONGEST_RETRY = timedelta(minutes=15)

SENT, REFUSED, LATER = "sent", "refused", "later"
BLOCKED = "blocked"


# says when and where, in the words of the day it is read on
def reminder_text(event: Event, language: str, now: datetime) -> str:
    start = event_start(event)
    today = now.astimezone(start.tzinfo).date()
    clock = start.strftime("%H:%M")
    if start.date() == today:
        when = t("reminder.today", language, time=clock)
    elif start.date() == today + timedelta(days=1):
        when = t("reminder.tomorrow", language, time=clock)
    else:
        when = t("reminder.date", language, date=start.strftime("%d.%m"), time=clock)
    lines = [f"<b>{html.escape(event.title)}</b>", when]
    if event.location:
        lines.append(html.escape(event.location))
    return "\n".join(lines)


def _give_up(reminder: Reminder) -> None:
    reminder.status = ReminderStatus.FAILED.value
    reminder.next_attempt_at = None


# a dropped connection must not cost the reminder, it is tried until the start
def _retry_later(reminder: Reminder | EventNotice, now: datetime) -> None:
    wait = min(FIRST_RETRY * 2 ** min(reminder.attempts, 6), LONGEST_RETRY)
    reminder.attempts += 1
    reminder.next_attempt_at = now + wait


async def _deliver(send: Callable[[], Awaitable[object]], context: str) -> str:
    try:
        await call_with_telegram_backoff(send, context=context)
    except TelegramForbiddenError as exc:
        logger.info("%s has no chat to go to: %s", context, exc)
        return BLOCKED
    except TelegramBadRequest as exc:
        logger.warning("%s refused by telegram: %s", context, exc)
        return REFUSED
    except Exception as exc:
        logger.warning("%s will be tried again: %s", context, exc)
        return LATER
    return SENT


async def _send(
    bot: Bot,
    user: User,
    text: str,
    shown: Event | None,
    language: str,
    item: Reminder | EventNotice,
) -> str:
    async def send() -> None:
        keyboard = None
        if shown is not None:
            me = await bot.me()
            keyboard = build_event_page_keyboard(
                shown, bot_username=me.username, label=t("reminder.open", language)
            )
        await bot.send_message(
            user.telegram_id, text, parse_mode="HTML", reply_markup=keyboard
        )

    return await _deliver(send, f"{type(item).__name__} {item.id}")


async def deliver_reminder(
    bot: Bot, session: AsyncSession, reminder: Reminder, now: datetime
) -> None:
    event, user = reminder.event, reminder.user
    # users who came from numer alone have no chat to write to
    if user.telegram_id <= 0 or now >= event_start(event):
        _give_up(reminder)
        return
    language = telegram_language(user.language_code)
    text = reminder_text(event, language, now)
    result = await _send(bot, user, text, event, language, reminder)
    if result == LATER:
        _retry_later(reminder, now)
    elif result == SENT:
        reminder.status = ReminderStatus.SENT.value
        reminder.sent_at = datetime.now(UTC)
        reminder.next_attempt_at = None
    else:
        _give_up(reminder)
        if result == BLOCKED:
            # numer reminds again once it has asked for the list
            await choose_reminders(session, user, FROM_NUMER)


def notice_text(event: Event, kind: str, language: str, now: datetime) -> str:
    return f"{t(f'notice.{kind}', language)}\n{reminder_text(event, language, now)}"


async def deliver_notice(
    bot: Bot, session: AsyncSession, notice: EventNotice, now: datetime
) -> None:
    event, user = notice.event, notice.user
    if notice.kind == REVIEW:
        moderator = await find_moderator(session, user.telegram_id)
        if not is_waiting(event) or moderator is None:
            await session.delete(notice)
            return
        outcome = await _deliver(
            lambda: send_review_card(bot, user, event), f"request {event.id}"
        )
        if outcome == LATER:
            _retry_later(notice, now)
        else:
            await session.delete(notice)
        return
    is_on = event.status == EventStatus.APPROVED.value
    # a cancelled event can be back and a moved one gone before this was sent
    is_true = is_on == (notice.kind == MOVED)
    if is_true and user.telegram_id > 0 and now < event_start(event):
        language = telegram_language(user.language_code)
        text = notice_text(event, notice.kind, language, now)
        shown = None if notice.kind == CANCELLED else event
        if await _send(bot, user, text, shown, language, notice) == LATER:
            _retry_later(notice, now)
            return
    await session.delete(notice)


async def get_due_notice(session: AsyncSession) -> EventNotice | None:
    return await session.scalar(
        select(EventNotice)
        .where(
            or_(
                EventNotice.next_attempt_at.is_(None),
                EventNotice.next_attempt_at <= datetime.now(UTC),
            )
        )
        .options(
            selectinload(EventNotice.user),
            selectinload(EventNotice.event).selectinload(Event.category),
        )
        .order_by(EventNotice.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )


async def deliver_due_notices(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    while True:
        heartbeat.beat("reminders")
        async with session_factory() as session:
            notice = await get_due_notice(session)
            if notice is None:
                return
            await deliver_notice(bot, session, notice, datetime.now(UTC))
            await session.commit()
        await pause_between_telegram_deliveries()


async def deliver_due_reminders(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    while True:
        heartbeat.beat("reminders")
        async with session_factory() as session:
            due = await get_due_reminders(session)
            if not due:
                return
            await deliver_reminder(bot, session, due[0], datetime.now(UTC))
            await session.commit()
        await pause_between_telegram_deliveries()


async def run_reminders(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    while True:
        heartbeat.beat("reminders")
        try:
            await deliver_due_reminders(bot, session_factory)
            await deliver_due_notices(bot, session_factory)
        except Exception as exc:
            logger.exception("error in reminder task: %s", exc)
        await asyncio.sleep(POLL_SECONDS)
