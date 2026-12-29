from datetime import UTC, datetime

from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.types import Chat as TelegramChat
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics import EventAnalytics
from app.models.chat import Chat, ChatCategorySetting, DashboardMessage
from app.models.event import EventCategory, EventDetailMessage
from app.services.telegram.telegram_delivery import is_bot_removed_error

GROUP_CHAT_TYPES = {"group", "supergroup", "channel"}


# use timezone-aware utc timestamps
def utcnow() -> datetime:
    return datetime.now(UTC)


# find a registered chat by telegram id
async def get_chat_by_telegram_id(
    session: AsyncSession,
    telegram_chat_id: int,
) -> Chat | None:
    result = await session.execute(
        select(Chat).where(Chat.telegram_chat_id == telegram_chat_id),
    )
    return result.scalar_one_or_none()


# remove chat data after bot leaves or cleanup runs
async def delete_chat_by_id(session: AsyncSession, chat_id: int) -> None:
    chat = await session.get(Chat, chat_id)
    if chat is not None:
        await session.execute(
            delete(EventAnalytics).where(
                EventAnalytics.chat_id == chat.telegram_chat_id,
            )
        )
        await session.delete(chat)


# keep removed chats for history while disabling delivery
async def mark_chat_inactive(session: AsyncSession, chat: Chat) -> None:
    chat.is_active = False
    chat.removed_at = utcnow()
    chat.registration_status = "inactive"
    await session.execute(
        delete(EventAnalytics).where(
            EventAnalytics.chat_id == chat.telegram_chat_id,
        )
    )


# a group left by an earlier bot token stays unreachable, trying it would hold up
# the cards of every other group
def belongs_to_bot(bot_id: int):
    return or_(Chat.bot_id.is_(None), Chat.bot_id == bot_id)


# remove all chat-owned records in dependency order
async def delete_chat_data(session: AsyncSession, chat: Chat) -> None:
    await session.execute(
        delete(EventAnalytics).where(
            EventAnalytics.chat_id == chat.telegram_chat_id,
        )
    )
    await session.delete(chat)


# keep chat metadata synced from telegram updates
async def register_chat(
    session: AsyncSession,
    telegram_chat: TelegramChat,
    created_by_user_id: int | None,
    bot_id: int | None = None,
) -> Chat:
    chat = await get_chat_by_telegram_id(session, telegram_chat.id)

    if chat is None:
        chat = Chat(
            telegram_chat_id=telegram_chat.id,
            created_by_user_id=created_by_user_id,
            connected_at=utcnow(),
        )
        session.add(chat)

    chat.title = telegram_chat.title
    chat.username = telegram_chat.username
    chat.chat_type = getattr(telegram_chat.type, "value", telegram_chat.type)
    chat.bot_id = bot_id
    chat.is_active = True
    if chat.connected_at is None:
        chat.connected_at = utcnow()
    chat.removed_at = None
    chat.last_activity_at = utcnow()

    await session.flush()
    await ensure_all_categories_enabled(session, chat)
    await session.flush()
    return chat


# update chat activity after observed messages
async def record_chat_activity(
    session: AsyncSession,
    telegram_chat: TelegramChat,
) -> Chat | None:
    chat_type = getattr(telegram_chat.type, "value", telegram_chat.type)
    if chat_type not in GROUP_CHAT_TYPES:
        return None

    chat = await get_chat_by_telegram_id(session, telegram_chat.id)
    if chat is None:
        return None

    chat.title = telegram_chat.title or chat.title
    chat.username = telegram_chat.username or chat.username
    chat.chat_type = chat_type
    chat.last_activity_at = utcnow()
    return chat


# what the bot may do here, in a group it needs nothing but writing
def permissions_from_chat_member(member, chat_type: str | None = None) -> dict:
    is_admin = member.status in {
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.CREATOR,
    }

    def right(key: str) -> bool:
        return is_admin and bool(getattr(member, key, False))

    if chat_type == "channel":
        can_write = right("can_post_messages")
    elif member.status == ChatMemberStatus.RESTRICTED:
        can_write = bool(getattr(member, "can_send_messages", False))
    else:
        can_write = is_admin or member.status == ChatMemberStatus.MEMBER
    return {
        "can_write": can_write,
        "can_delete_messages": right("can_delete_messages"),
        "can_pin_messages": right("can_pin_messages"),
    }


# a new group follows every category from the start, nobody has to set it up
def mark_set_up(chat: Chat) -> None:
    chat.categories_selected = True
    chat.registration_status = "setup_complete"


# summarize setup state for admin screens
def connected_group_status(chat: Chat) -> str:
    if not chat.is_active or chat.registration_status == "inactive":
        return "inactive"

    permissions = chat.permissions_status or {}
    if permissions.get("can_write") is False:
        return "missing_permissions"

    if chat.registration_status != "setup_complete" or not chat.categories_selected:
        return "setup_required"

    if chat.dashboard_message is None:
        return "setup_required"

    return "active"


# refresh chat metadata from telegram when possible
async def sync_chat_telegram_metadata(
    session: AsyncSession,
    bot: Bot,
    chat: Chat,
    *,
    telegram_chat: TelegramChat | None = None,
) -> Chat:
    if telegram_chat is not None:
        chat.title = telegram_chat.title or chat.title
        chat.username = telegram_chat.username or chat.username
        chat.chat_type = getattr(telegram_chat.type, "value", telegram_chat.type)

    try:
        full_chat = await bot.get_chat(chat.telegram_chat_id)
        chat.title = full_chat.title or chat.title
        chat.username = full_chat.username or chat.username
        chat.chat_type = getattr(full_chat.type, "value", full_chat.type)
        invite_link = getattr(full_chat, "invite_link", None)
        if invite_link:
            chat.invite_link = invite_link
        elif chat.username:
            chat.invite_link = f"https://t.me/{chat.username}"
    except Exception:
        if chat.username:
            chat.invite_link = f"https://t.me/{chat.username}"

    try:
        chat.member_count = await bot.get_chat_member_count(chat.telegram_chat_id)
    except Exception:
        pass

    try:
        bot_member = await bot.get_chat_member(chat.telegram_chat_id, bot.id)
        chat.permissions_status = permissions_from_chat_member(
            bot_member, chat.chat_type
        )
        chat.is_active = bot_member.status not in {
            ChatMemberStatus.KICKED,
            ChatMemberStatus.LEFT,
        }
        if chat.is_active:
            chat.removed_at = None
            if chat.registration_status == "inactive":
                chat.registration_status = "pending_permissions"
        else:
            await delete_chat_data(session, chat)
            await session.flush()
            return chat
    except Exception as exc:
        if is_bot_removed_error(exc):
            await delete_chat_data(session, chat)
            await session.flush()
            return chat

    if chat.connected_at is None:
        chat.connected_at = chat.created_at or utcnow()

    await session.flush()
    return chat


# backfill new active categories for existing chats
async def ensure_all_categories_enabled(session: AsyncSession, chat: Chat) -> None:
    categories = (
        (
            await session.execute(
                select(EventCategory).where(EventCategory.is_active.is_(True)),
            )
        )
        .scalars()
        .all()
    )

    existing_category_ids = set(
        (
            await session.execute(
                select(ChatCategorySetting.category_id).where(
                    ChatCategorySetting.chat_id == chat.id,
                ),
            )
        )
        .scalars()
        .all(),
    )

    for category in categories:
        if category.id not in existing_category_ids:
            session.add(
                ChatCategorySetting(
                    chat_id=chat.id,
                    category_id=category.id,
                    is_enabled=True,
                ),
            )


# load category toggles in display order
async def get_chat_category_settings(
    session: AsyncSession,
    chat_id: int,
) -> list[ChatCategorySetting]:
    result = await session.execute(
        select(ChatCategorySetting)
        .where(ChatCategorySetting.chat_id == chat_id)
        .options(selectinload(ChatCategorySetting.category))
        .join(EventCategory)
        .order_by(EventCategory.sort_order, EventCategory.name)
    )
    return list(result.scalars().all())


# flip one chat category subscription
async def toggle_chat_category(
    session: AsyncSession,
    chat_id: int,
    category_id: int,
) -> bool:
    result = await session.execute(
        select(ChatCategorySetting).where(
            ChatCategorySetting.chat_id == chat_id,
            ChatCategorySetting.category_id == category_id,
        )
    )
    setting = result.scalar_one_or_none()
    if setting:
        setting.is_enabled = not setting.is_enabled
        return setting.is_enabled
    return False


# serialises membership, settings and migration updates for one telegram chat
async def lock_chat(session: AsyncSession, telegram_chat_id: int) -> None:
    # group ids are negative, so they never share a key with the positive event locks
    await session.execute(select(func.pg_advisory_xact_lock(int(telegram_chat_id))))


# a group upgraded to a supergroup gets a new id, so move its settings there
async def migrate_chat(
    session: AsyncSession,
    old_telegram_chat_id: int,
    new_telegram_chat_id: int,
) -> Chat | None:
    await lock_chat(session, new_telegram_chat_id)
    old_chat = await get_chat_by_telegram_id(session, old_telegram_chat_id)
    if old_chat is None:
        return await get_chat_by_telegram_id(session, new_telegram_chat_id)

    posted_id = None
    new_chat = await get_chat_by_telegram_id(session, new_telegram_chat_id)
    if new_chat is not None:
        # the supergroup may have got its list before this notice came
        posted_id = await session.scalar(
            select(DashboardMessage.message_id).where(
                DashboardMessage.chat_id == new_chat.id
            )
        )
        await delete_chat_data(session, new_chat)
        await session.flush()

    await session.execute(
        update(EventAnalytics)
        .where(EventAnalytics.chat_id == old_telegram_chat_id)
        .values(chat_id=new_telegram_chat_id)
    )
    # message ids of the old group do not resolve in the supergroup
    await session.execute(
        delete(DashboardMessage).where(DashboardMessage.chat_id == old_chat.id)
    )
    await session.execute(
        delete(EventDetailMessage).where(EventDetailMessage.chat_id == old_chat.id)
    )
    old_chat.telegram_chat_id = new_telegram_chat_id
    old_chat.chat_type = "supergroup"
    old_chat.setup_message_id = None
    if posted_id is not None:
        session.add(DashboardMessage(chat_id=old_chat.id, message_id=posted_id))
    old_chat.is_active = True
    old_chat.removed_at = None
    await session.flush()
    return old_chat
