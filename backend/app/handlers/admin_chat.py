import logging
from aiogram import F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.types import ChatMemberUpdated, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.telegram.chats import (
    delete_chat_data,
    get_chat_by_telegram_id,
    lock_chat,
    record_chat_activity,
)

router = Router(name="admin_chat")
logger = logging.getLogger(__name__)


# handles the bot being removed from a chat
@router.my_chat_member(
    F.new_chat_member.status.in_({ChatMemberStatus.KICKED, ChatMemberStatus.LEFT})
)
# handle bot removed
async def handle_bot_removed(update: ChatMemberUpdated, session: AsyncSession) -> None:
    # only care about group chats
    if update.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP, ChatType.CHANNEL}:
        return

    await lock_chat(session, update.chat.id)
    chat = await get_chat_by_telegram_id(session, update.chat.id)
    if chat is None:
        return

    await delete_chat_data(session, chat)
    await session.commit()
    logger.info(
        "bot removed from chat %s (%d) — chat data deleted",
        update.chat.title,
        update.chat.id,
    )


# handle group activity
@router.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def handle_group_activity(message: Message, session: AsyncSession) -> None:
    await record_chat_activity(session, message.chat)
    await session.commit()


# handle channel activity
@router.channel_post()
async def handle_channel_activity(message: Message, session: AsyncSession) -> None:
    await record_chat_activity(session, message.chat)
    await session.commit()
