from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandStart
from aiogram.types import ChatMemberUpdated, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Chat
from app.services.accounts.users import upsert_user_from_telegram
from app.services.rate_limit import check_bot_rate_limit
from app.services.telegram.chats import (
    get_chat_by_telegram_id,
    lock_chat,
    mark_set_up,
    migrate_chat,
    permissions_from_chat_member,
    register_chat,
    sync_chat_telegram_metadata,
)
from app.services.telegram.dashboard import (
    create_or_update_dashboard_message,
    get_dashboard_message,
    pin_dashboard_message_silently,
)
from app.services.telegram.group_admins import GROUP_CHAT_TYPES

router = Router(name="group_setup")

PRESENT_STATUSES = {
    ChatMemberStatus.MEMBER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.RESTRICTED,
}
# bounds the lists posted when a bot is added and removed over and over
LISTS_PER_HOUR = 5


async def _post_list(session: AsyncSession, bot: Bot, chat: Chat) -> None:
    try:
        await create_or_update_dashboard_message(session=session, bot=bot, chat=chat)
    except TelegramAPIError:
        # the group stays registered and the next sweep posts the list
        return


async def _present_chat(
    session: AsyncSession, bot: Bot, update: ChatMemberUpdated
) -> Chat:
    user = None
    if update.from_user:
        user = await upsert_user_from_telegram(session, update.from_user)
    await lock_chat(session, update.chat.id)
    chat = await get_chat_by_telegram_id(session, update.chat.id)
    if chat is None:
        chat = await register_chat(
            session=session,
            telegram_chat=update.chat,
            created_by_user_id=user.id if user else None,
            bot_id=bot.id,
        )
    await sync_chat_telegram_metadata(session, bot, chat, telegram_chat=update.chat)
    chat_type = getattr(update.chat.type, "value", update.chat.type)
    chat.permissions_status = permissions_from_chat_member(
        update.new_chat_member, chat_type
    )
    return chat


# the bot was added, or its rights changed
@router.my_chat_member(F.new_chat_member.status.in_(PRESENT_STATUSES))
async def handle_bot_present(
    update: ChatMemberUpdated, bot: Bot, session: AsyncSession
) -> None:
    # a channel list would reach every subscriber, so channels are only recorded
    is_channel = update.chat.type == ChatType.CHANNEL
    if update.chat.type not in GROUP_CHAT_TYPES and not is_channel:
        return

    chat = await _present_chat(session, bot, update)
    if is_channel or not chat.permissions_status["can_write"]:
        await session.commit()
        return

    mark_set_up(chat)
    shown = await get_dashboard_message(session, chat.id)
    if shown is not None:
        if chat.permissions_status["can_pin_messages"]:
            await pin_dashboard_message_silently(bot, chat, shown.message_id)
    elif await check_bot_rate_limit(update.chat.id, "group_list", LISTS_PER_HOUR, 3600):
        await _post_list(session, bot, chat)
    await session.commit()


# the startgroup link also posts /start, the list is the answer to it
@router.message(CommandStart(), F.chat.type.in_(GROUP_CHAT_TYPES))
async def handle_group_start(message: Message, bot: Bot) -> None:
    try:
        await bot.delete_message(message.chat.id, message.message_id)
    except TelegramAPIError:
        # only an administrator may delete it
        return


# telegram tells the old group and the new supergroup, whichever lands first moves the data
@router.message(F.migrate_to_chat_id)
async def handle_migrated_away(message: Message, session: AsyncSession) -> None:
    await migrate_chat(session, message.chat.id, message.migrate_to_chat_id)
    await session.commit()


@router.message(F.migrate_from_chat_id)
async def handle_migrated_here(
    message: Message, bot: Bot, session: AsyncSession
) -> None:
    chat = await migrate_chat(session, message.migrate_from_chat_id, message.chat.id)
    if chat is None:
        return
    await sync_chat_telegram_metadata(session, bot, chat, telegram_chat=message.chat)
    mark_set_up(chat)
    await _post_list(session, bot, chat)
    await session.commit()
