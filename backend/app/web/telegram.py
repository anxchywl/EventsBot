from __future__ import annotations

from time import monotonic

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.utils.token import TokenValidationError

from app.config import get_settings


_bot_username: str | None = None
_web_bot: Bot | None = None
_username_retry_at = 0.0
USERNAME_RETRY_SECONDS = 30


def get_web_bot() -> Bot:
    global _web_bot
    if _web_bot is None:
        _web_bot = Bot(token=get_settings().bot_token.get_secret_value())
    return _web_bot


async def close_web_bot() -> None:
    global _web_bot
    if _web_bot is not None:
        await _web_bot.session.close()
        _web_bot = None


# cache bot username for telegram mini app links
async def get_bot_username() -> str | None:
    global _bot_username, _username_retry_at
    if _bot_username:
        return _bot_username
    # public pages ask on every load, so a telegram outage is not retried per request
    if monotonic() < _username_retry_at:
        return None
    try:
        me = await get_web_bot().get_me()
    except (TelegramAPIError, TokenValidationError, OSError):
        _username_retry_at = monotonic() + USERNAME_RETRY_SECONDS
        return None
    _bot_username = me.username
    return _bot_username
