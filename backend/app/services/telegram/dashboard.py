from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import InputRichMessage, Message
from sqlalchemy import false, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.chat import Chat, ChatCategorySetting, DashboardMessage
from app.models.event import Event, EventCategory
from app.services.catalog.events import ensure_event_public_token, event_has_ended
from app.services.telegram.dashboard_view import render_dashboard
from app.services.telegram.telegram_delivery import call_with_telegram_backoff

logger = logging.getLogger(__name__)


# an unchanged list is still written once an hour, so a deleted one comes back
UNCHANGED_REFRESH = timedelta(hours=1)
MOVED = "The list of events moved to the end of the chat."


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


# the events of the categories a chat follows, as telegram shows them
async def dashboard_html(
    session: AsyncSession, bot: Bot, chat: Chat, *, with_settings: bool
) -> str:
    enabled_ids = [item.id for item in await get_enabled_categories(session, chat.id)]
    today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    events = await session.scalars(
        select(Event)
        .where(
            Event.status == "approved",
            # one from last night may still go on
            Event.event_date >= today - timedelta(days=1),
            Event.category_id.in_(enabled_ids) if enabled_ids else false(),
        )
        .order_by(Event.event_date, Event.event_time)
    )
    upcoming = [event for event in events if not event_has_ended(event)]
    for event in upcoming:
        ensure_event_public_token(event)
    await session.flush()
    username = (await bot.me()).username
    return render_dashboard(
        upcoming, bot_username=username, with_settings=with_settings
    )


async def _send_list(bot: Bot, chat: Chat, html: str) -> Message:
    return await call_with_telegram_backoff(
        lambda: bot.send_rich_message(
            chat_id=chat.telegram_chat_id,
            rich_message=InputRichMessage(html=html),
            disable_notification=True,
        ),
        context=f"send dashboard to chat {chat.telegram_chat_id}",
    )


# creates or updates a chat dashboard message
async def create_or_update_dashboard_message(
    session: AsyncSession,
    bot: Bot,
    chat: Chat,
    *,
    only_changes: bool = False,
) -> DashboardMessage:
    if chat.chat_type == "private":
        raise ValueError(
            "Dashboards are only sent to groups, supergroups, and channels."
        )

    text = await dashboard_html(
        session, bot, chat, with_settings=chat.chat_type != "channel"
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
        sent_message = await _send_list(bot, chat, text)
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
    # a plain member may not pin, an admin can do it by hand once
    can_pin = (chat.permissions_status or {}).get("can_pin_messages")
    if not can_pin and chat.chat_type != "channel":
        return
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
            lambda: bot.edit_message_text(
                chat_id=chat.telegram_chat_id,
                message_id=dashboard_message.message_id,
                rich_message=InputRichMessage(html=text),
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
            sent_message = await _send_list(bot, chat, text)
            dashboard_message.message_id = sent_message.message_id
            return
        raise


# puts the list at the end of the chat, for a group where it scrolled away
async def repost_dashboard(session: AsyncSession, bot: Bot, chat: Chat) -> None:
    shown = await get_dashboard_message(session, chat.id)
    old_id = shown.message_id if shown else None
    if shown is not None:
        await session.delete(shown)
        await session.flush()
    await create_or_update_dashboard_message(session=session, bot=bot, chat=chat)
    if old_id is None:
        return
    try:
        await bot.delete_message(chat.telegram_chat_id, old_id)
    except TelegramAPIError:
        await _leave_a_note(bot, chat, old_id)


# a message older than two days can only be edited, it must not show old events
async def _leave_a_note(bot: Bot, chat: Chat, message_id: int) -> None:
    try:
        await bot.edit_message_text(
            chat_id=chat.telegram_chat_id, message_id=message_id, text=MOVED
        )
    except TelegramAPIError as error:
        logger.info("old list of chat %s left: %s", chat.id, error)
