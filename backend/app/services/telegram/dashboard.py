from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods.base import TelegramMethod
from aiogram.types import Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Any, Dict, Optional, Union

from app.models.chat import Chat, ChatCategorySetting, DashboardMessage
from app.models.event import Event, EventCategory
from app.services.telegram.event_cards import render_dashboard_event_row
from app.services.catalog.events import ensure_event_public_token
from app.services.telegram.telegram_delivery import call_with_telegram_backoff

logger = logging.getLogger(__name__)


class SendRichMessage(TelegramMethod[Message]):
    __returning__ = Message
    __api_method__ = "sendRichMessage"

    chat_id: Union[int, str]
    rich_message: Dict[str, Any]
    disable_notification: Optional[bool] = None


class EditMessageTextRich(TelegramMethod[Union[Message, bool]]):
    __returning__ = Union[Message, bool]
    __api_method__ = "editMessageText"

    chat_id: Optional[Union[int, str]] = None
    message_id: Optional[int] = None
    rich_message: Dict[str, Any]


from zoneinfo import ZoneInfo
from app.config import get_settings


# an unchanged list is still written once an hour, so a deleted one comes back
UNCHANGED_REFRESH = timedelta(hours=1)

IMMEDIATE_GROUPS = ("Today", "Tomorrow", "This Week")

# date-cell style per group: relative buckets need less, calendar months need the day
GROUP_DATE_STYLE = {
    "Today": None,
    "Tomorrow": None,
    "This Week": "weekday",
}


# builds the dashboard message text for a chat
def render_dashboard(
    chat: Chat,
    enabled_categories: list[EventCategory],
    upcoming_events: list[Event],
    bot_username: str | None = None,
) -> str:
    header = "<b>Upcoming events</b>"

    if not upcoming_events:
        return (
            f"{header}<blockquote>Nothing scheduled yet — check back soon.</blockquote>"
        )

    # group events by relative date, preserving the caller's chronological order
    settings = get_settings()
    tz = ZoneInfo(settings.app_timezone)
    today = datetime.now(tz).date()

    grouped: dict[str, list[Event]] = {name: [] for name in IMMEDIATE_GROUPS}

    for event in upcoming_events:
        days_diff = (event.event_date - today).days
        if days_diff == 0:
            grouped["Today"].append(event)
        elif days_diff == 1:
            grouped["Tomorrow"].append(event)
        elif 1 < days_diff <= 7:
            grouped["This Week"].append(event)
        else:
            if event.event_date.year == today.year:
                group_name = event.event_date.strftime("%B")
            else:
                group_name = event.event_date.strftime("%B %Y")
            grouped.setdefault(group_name, []).append(event)

    sections: list[str] = [header]
    opened_a_group = False

    for group_name, events in grouped.items():
        if not events:
            continue

        is_immediate = group_name in IMMEDIATE_GROUPS
        date_style = GROUP_DATE_STYLE.get(group_name, "date")

        rows = "".join(
            render_dashboard_event_row(
                event,
                bot_username=bot_username,
                date_style=date_style,
            )
            for event in events
        )
        table = f"<table>{rows}</table>"

        # keep relative buckets open, and always open the first visible group so
        # the digest never renders as a wall of collapsed headers; later months
        # collapse to stay compact
        is_open = is_immediate or not opened_a_group
        opened_a_group = True
        details_tag = "<details open>" if is_open else "<details>"
        summary = f"<summary><b>{group_name}</b>  ·  {len(events)}</summary>"
        sections.append(f"{details_tag}{summary}{table}</details>")

    return "".join(sections)


# loads categories enabled for a chat
async def get_enabled_categories(
    session: AsyncSession,
    chat_id: int,
) -> list[EventCategory]:
    result = await session.execute(
        select(EventCategory)
        .join(ChatCategorySetting, ChatCategorySetting.category_id == EventCategory.id)
        .where(
            ChatCategorySetting.chat_id == chat_id,
            ChatCategorySetting.is_enabled.is_(True),
            EventCategory.is_active.is_(True),
        )
        .order_by(EventCategory.sort_order, EventCategory.name),
    )
    return list(result.scalars().all())


# finds the stored dashboard message for a chat
async def get_dashboard_message(
    session: AsyncSession,
    chat_id: int,
) -> DashboardMessage | None:
    result = await session.execute(
        select(DashboardMessage).where(DashboardMessage.chat_id == chat_id),
    )
    return result.scalar_one_or_none()


# creates or updates a chat dashboard message
async def create_or_update_dashboard_message(
    session: AsyncSession,
    bot: Bot,
    chat: Chat,
    *,
    only_changes: bool = False,
) -> DashboardMessage:
    from sqlalchemy.orm import selectinload
    from sqlalchemy import false

    if chat.chat_type == "private":
        raise ValueError(
            "Dashboards are only sent to groups, supergroups, and channels."
        )

    enabled_categories = await get_enabled_categories(session, chat.id)
    enabled_cat_ids = [c.id for c in enabled_categories]

    from app.config import get_settings
    from zoneinfo import ZoneInfo

    settings = get_settings()
    tz = ZoneInfo(settings.app_timezone)
    today = datetime.now(tz).date()

    events_stmt = (
        select(Event)
        .where(
            Event.status == "approved",
            Event.event_date >= today,
            Event.category_id.in_(enabled_cat_ids) if enabled_cat_ids else false(),
        )
        .order_by(Event.event_date, Event.event_time)
        .options(selectinload(Event.detail_messages))
    )
    events_res = await session.execute(events_stmt)
    upcoming_events = events_res.scalars().all()
    for event in upcoming_events:
        ensure_event_public_token(event)
    await session.flush()

    bot_user = await bot.get_me()

    # render and hash the latest dashboard content
    text = render_dashboard(
        chat,
        enabled_categories,
        upcoming_events,
        bot_username=bot_user.username,
    )
    text_hash = sha256(text.encode("utf-8")).hexdigest()

    dashboard_message = await get_dashboard_message(session, chat.id)

    now = datetime.now(UTC)
    if (
        only_changes
        and dashboard_message is not None
        and dashboard_message.last_render_hash == text_hash
        and dashboard_message.last_rendered_at is not None
        and now - dashboard_message.last_rendered_at < UNCHANGED_REFRESH
    ):
        return dashboard_message

    shown_id = dashboard_message.message_id if dashboard_message else None

    # create the message once or edit the existing one
    if dashboard_message is None:
        sent_message = await call_with_telegram_backoff(
            lambda: bot(
                SendRichMessage(
                    chat_id=chat.telegram_chat_id,
                    rich_message={"html": text},
                    disable_notification=True,
                )
            ),
            context=f"send dashboard to chat {chat.telegram_chat_id}",
        )
        dashboard_message = DashboardMessage(
            chat_id=chat.id,
            message_id=sent_message.message_id,
        )
        session.add(dashboard_message)
    else:
        await edit_or_recreate_dashboard_message(
            bot=bot,
            chat=chat,
            dashboard_message=dashboard_message,
            text=text,
        )

    # an admin who unpinned the list keeps it unpinned until a new one is posted
    if not only_changes or dashboard_message.message_id != shown_id:
        await pin_dashboard_message_silently(bot, chat, dashboard_message.message_id)

    dashboard_message.last_rendered_at = now
    dashboard_message.last_render_hash = text_hash
    await session.flush()
    return dashboard_message


# pin dashboard message silently
async def pin_dashboard_message_silently(
    bot: Bot,
    chat: Chat,
    message_id: int,
) -> None:
    try:
        await bot.pin_chat_message(
            chat_id=chat.telegram_chat_id,
            message_id=message_id,
            disable_notification=True,
        )
    except Exception as exc:
        permissions = dict(chat.permissions_status or {})
        permissions["can_pin_messages"] = False
        chat.permissions_status = permissions
        logger.warning(
            "dashboard pin failed chat=%s message=%s: %s",
            chat.id,
            message_id,
            exc,
        )


# edits a dashboard message or recreates it when needed
async def edit_or_recreate_dashboard_message(
    bot: Bot,
    chat: Chat,
    dashboard_message: DashboardMessage,
    text: str,
) -> None:
    try:
        await call_with_telegram_backoff(
            lambda: bot(
                EditMessageTextRich(
                    chat_id=chat.telegram_chat_id,
                    message_id=dashboard_message.message_id,
                    rich_message={"html": text},
                )
            ),
            context=f"edit dashboard in chat {chat.telegram_chat_id}",
        )
    except TelegramBadRequest as error:
        # ignore no-op edits from telegram
        message = str(error).lower()
        if "message is not modified" in message:
            return
        if (
            "message to edit not found" in message
            or "message can't be edited" in message
        ):
            sent_message = await call_with_telegram_backoff(
                lambda: bot(
                    SendRichMessage(
                        chat_id=chat.telegram_chat_id,
                        rich_message={"html": text},
                        disable_notification=True,
                    )
                ),
                context=f"recreate dashboard in chat {chat.telegram_chat_id}",
            )
            dashboard_message.message_id = sent_message.message_id
            return
        raise
