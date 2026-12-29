from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods.base import TelegramMethod
from aiogram.types import Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Any, Dict, Optional, Union

from app.config import get_settings
from app.models.chat import Chat, ChatCategorySetting, DashboardMessage
from app.models.event import Event, EventCategory
from app.services.catalog.events import ensure_event_public_token, event_has_ended
from app.services.telegram.dashboard_view import render_dashboard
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


# an unchanged list is still written once an hour, so a deleted one comes back
UNCHANGED_REFRESH = timedelta(hours=1)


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

    today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()

    events_stmt = (
        select(Event)
        .where(
            Event.status == "approved",
            # one from last night may still go on
            Event.event_date >= today - timedelta(days=1),
            Event.category_id.in_(enabled_cat_ids) if enabled_cat_ids else false(),
        )
        .order_by(Event.event_date, Event.event_time)
        .options(selectinload(Event.detail_messages))
    )
    events_res = await session.execute(events_stmt)
    upcoming_events = [
        event for event in events_res.scalars().all() if not event_has_ended(event)
    ]
    for event in upcoming_events:
        ensure_event_public_token(event)
    await session.flush()

    bot_user = await bot.get_me()

    # render and hash the latest dashboard content
    text = render_dashboard(upcoming_events, bot_username=bot_user.username)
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
