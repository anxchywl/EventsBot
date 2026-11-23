from __future__ import annotations

import asyncio
import html
import logging
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.localization import t, telegram_language
from app.models.enums import ReminderStatus
from app.models.event import Event
from app.models.reminder import Reminder
from app.services.event_cards import build_event_page_keyboard
from app.services.reminders import event_start, get_due_reminders
from app.services.telegram_delivery import (
    call_with_telegram_backoff,
    pause_between_telegram_deliveries,
)

logger = logging.getLogger(__name__)

POLL_SECONDS = 60.0
FIRST_RETRY = timedelta(minutes=1)
LONGEST_RETRY = timedelta(minutes=15)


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
def _retry_later(reminder: Reminder, now: datetime) -> None:
    wait = min(FIRST_RETRY * 2 ** min(reminder.attempts, 6), LONGEST_RETRY)
    reminder.attempts += 1
    reminder.next_attempt_at = now + wait


async def deliver_reminder(bot: Bot, reminder: Reminder, now: datetime) -> None:
    event, user = reminder.event, reminder.user
    # users who came from numer alone have no chat to write to
    if user.telegram_id <= 0 or now >= event_start(event):
        _give_up(reminder)
        return
    language = telegram_language(user.language_code)
    try:
        me = await bot.me()
        await call_with_telegram_backoff(
            lambda: bot.send_message(
                user.telegram_id,
                reminder_text(event, language, now),
                parse_mode="HTML",
                reply_markup=build_event_page_keyboard(
                    event,
                    bot_username=me.username,
                    label=t("reminder.open", language),
                ),
            ),
            context=f"send reminder {reminder.id}",
        )
    except (TelegramForbiddenError, TelegramBadRequest) as exc:
        logger.warning("reminder %s refused by telegram: %s", reminder.id, exc)
        _give_up(reminder)
    except Exception as exc:
        logger.warning("reminder %s will be tried again: %s", reminder.id, exc)
        _retry_later(reminder, now)
    else:
        reminder.status = ReminderStatus.SENT.value
        reminder.sent_at = datetime.now(UTC)
        reminder.next_attempt_at = None


async def deliver_due_reminders(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    while True:
        async with session_factory() as session:
            due = await get_due_reminders(session)
            if not due:
                return
            await deliver_reminder(bot, due[0], datetime.now(UTC))
            await session.commit()
        await pause_between_telegram_deliveries()


async def run_reminders(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    while True:
        try:
            await deliver_due_reminders(bot, session_factory)
        except Exception as exc:
            logger.exception("error in reminder task: %s", exc)
        await asyncio.sleep(POLL_SECONDS)
