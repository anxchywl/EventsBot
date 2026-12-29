from __future__ import annotations

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from app.services.telegram.telegram_delivery import call_with_telegram_backoff

CANCELLED = "This event was cancelled or removed."


# a bot may delete its own message for two days only, after that it says what happened
async def remove_event_card(
    bot: Bot, *, chat_id: int, message_id: int, explain: bool
) -> None:
    try:
        await call_with_telegram_backoff(
            lambda: bot.delete_message(chat_id=chat_id, message_id=message_id),
            context=f"delete event card in chat {chat_id}",
        )
    except TelegramBadRequest as error:
        if not explain or "can't be deleted" not in str(error).lower():
            raise
        await _say_cancelled(bot, chat_id, message_id)


async def _say_cancelled(bot: Bot, chat_id: int, message_id: int) -> None:
    try:
        await bot.edit_message_caption(
            chat_id=chat_id, message_id=message_id, caption=CANCELLED
        )
    except TelegramBadRequest as error:
        if "no caption" not in str(error).lower():
            raise
        await bot.edit_message_text(
            chat_id=chat_id, message_id=message_id, text=CANCELLED
        )
