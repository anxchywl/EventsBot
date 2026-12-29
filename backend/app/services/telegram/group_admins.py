import logging

from aiogram import Bot
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Chat, Message

from app.config import get_settings

logger = logging.getLogger(__name__)

GROUP_CHAT_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}


# the list of administrators is open to a bot that is a plain member, asking for
# one person is not
async def is_group_admin(bot: Bot, chat: Chat, user_id: int) -> bool:
    if user_id in get_settings().admin_ids:
        return True
    if chat.type not in GROUP_CHAT_TYPES:
        return False
    try:
        members = await bot.get_chat_administrators(chat.id)
    except TelegramAPIError as error:
        logger.warning("administrators of %s not read: %s", chat.id, error)
        return False
    return any(member.user.id == user_id for member in members)


# telegram signs an anonymous administrator with the group itself
def is_anonymous_admin(message: Message) -> bool:
    sender_chat = message.sender_chat
    return sender_chat is not None and sender_chat.id == message.chat.id
