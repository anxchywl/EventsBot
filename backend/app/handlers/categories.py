import logging
from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.localization import t, telegram_language
from app.models.chat import ChatCategorySetting
from app.models.event import EventCategory
from app.services.telegram.chats import (
    get_chat_by_telegram_id,
    register_chat,
)
from app.services.telegram.event_sync import sync_chat_cards
from app.services.rate_limit import check_bot_rate_limit
from app.services.accounts.users import upsert_user_from_telegram

# defines the categories router
router = Router(name="categories")
logger = logging.getLogger(__name__)


# verifies admin permissions for chat management
async def check_admin_permission(event: Message | CallbackQuery, bot: Bot) -> bool:
    user_id = event.from_user.id
    settings = get_settings()

    # check global bot admins
    if user_id in settings.admin_ids:
        return True

    # check group chat administrators
    chat = event.message.chat if isinstance(event, CallbackQuery) else event.chat
    if chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}:
        try:
            member = await bot.get_chat_member(chat.id, user_id)
            if member.status in {
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.CREATOR,
                "owner",  # some versions/clients use owner
            }:
                return True
        except Exception as e:
            logger.warning(f"failed to check admin status for {user_id}: {e}")

    return False


# builds the inline keyboard for category selection
def get_category_settings_keyboard(
    categories: list, enabled_ids: set, language: str | None = None
):
    builder = InlineKeyboardBuilder()
    for cat in categories:
        status_emoji = "✅" if cat.id in enabled_ids else "❌"
        builder.button(
            text=f"{status_emoji} {cat.name}",
            callback_data=f"toggle_cat_{cat.id}",
        )
    builder.adjust(1)
    builder.button(
        text=t("group.button.done", language), callback_data="categories_done"
    )
    return builder.as_markup()


# load category selection
async def load_category_selection(
    session: AsyncSession,
    chat_id: int,
) -> tuple[list[EventCategory], set[int]]:
    cat_result = await session.execute(
        select(EventCategory)
        .where(EventCategory.is_active.is_(True))
        .order_by(EventCategory.sort_order, EventCategory.name)
    )
    categories = list(cat_result.scalars().all())

    set_result = await session.execute(
        select(ChatCategorySetting.category_id).where(
            ChatCategorySetting.chat_id == chat_id,
            ChatCategorySetting.is_enabled.is_(True),
        )
    )
    enabled_ids = set(set_result.scalars().all())
    return categories, enabled_ids


# show category chooser message
async def show_category_chooser_message(
    bot: Bot,
    chat_id: int,
    message_id: int,
    categories: list[EventCategory],
    enabled_ids: set[int],
    language: str | None = None,
) -> None:
    await bot.edit_message_text(
        chat_id=chat_id,
        message_id=message_id,
        text=t("group.categories", language),
        reply_markup=get_category_settings_keyboard(categories, enabled_ids, language),
    )


# enabled ids from markup
def enabled_ids_from_markup(callback: CallbackQuery) -> set[int]:
    enabled_ids: set[int] = set()
    if not callback.message or not callback.message.reply_markup:
        return enabled_ids

    for row in callback.message.reply_markup.inline_keyboard:
        for button in row:
            data = button.callback_data or ""
            if not data.startswith("toggle_cat_"):
                continue
            try:
                category_id = int(data.split("_")[2])
            except (IndexError, ValueError):
                continue
            if button.text.startswith("✅"):
                enabled_ids.add(category_id)
    return enabled_ids


# save category selection
async def save_category_selection(
    session: AsyncSession,
    chat_id: int,
    enabled_ids: set[int],
    categories: list[EventCategory],
) -> None:
    for category in categories:
        is_enabled = category.id in enabled_ids
        result = await session.execute(
            select(ChatCategorySetting).where(
                ChatCategorySetting.chat_id == chat_id,
                ChatCategorySetting.category_id == category.id,
            )
        )
        setting = result.scalar_one_or_none()
        if setting:
            setting.is_enabled = is_enabled
        else:
            session.add(
                ChatCategorySetting(
                    chat_id=chat_id,
                    category_id=category.id,
                    is_enabled=is_enabled,
                )
            )


# opens the chooser again, the buttons keep what is chosen
@router.message(Command("categories"))
async def cmd_categories(message: Message, session: AsyncSession, bot: Bot):
    if not await check_admin_permission(message, bot):
        return
    language = telegram_language(message.from_user.language_code)
    user = await upsert_user_from_telegram(session, message.from_user)
    chat = await register_chat(session, message.chat, user.id, bot_id=bot.id)
    await session.commit()
    categories, enabled_ids = await load_category_selection(session, chat.id)
    await message.answer(
        t("group.categories", language),
        reply_markup=get_category_settings_keyboard(categories, enabled_ids, language),
    )


# the chooser becomes the list
@router.callback_query(F.data == "categories_done")
async def process_categories_done(
    callback: CallbackQuery, session: AsyncSession, bot: Bot
):
    language = telegram_language(callback.from_user.language_code)
    if not await check_admin_permission(callback, bot):
        await callback.answer(t("group.admins_only", language), show_alert=True)
        return

    chat = await get_chat_by_telegram_id(session, callback.message.chat.id)
    if not chat:
        await callback.answer(t("group.not_registered", language), show_alert=True)
        return

    categories, old_ids = await load_category_selection(session, chat.id)
    enabled_ids = enabled_ids_from_markup(callback)
    await save_category_selection(session, chat.id, enabled_ids, categories)
    # a new group starts with the list alone, not with a card for every event
    if chat.categories_selected:
        await sync_chat_cards(session, chat.id, old_ids ^ enabled_ids)
    chat.categories_selected = True
    chat.setup_message_id = None

    from app.models.chat import DashboardMessage

    dashboard_message = await session.scalar(
        select(DashboardMessage).where(DashboardMessage.chat_id == chat.id)
    )
    if dashboard_message:
        # the chooser becomes the dashboard, so the previous one would go stale
        if dashboard_message.message_id != callback.message.message_id:
            try:
                await bot.delete_message(
                    chat_id=chat.telegram_chat_id,
                    message_id=dashboard_message.message_id,
                )
            except TelegramAPIError as exc:
                logger.info("failed to delete previous dashboard: %s", exc)
        dashboard_message.message_id = callback.message.message_id
    else:
        session.add(
            DashboardMessage(
                chat_id=chat.id,
                message_id=callback.message.message_id,
            )
        )
    await session.commit()

    from app.services.telegram.dashboard import create_or_update_dashboard_message

    await create_or_update_dashboard_message(session=session, bot=bot, chat=chat)
    await session.commit()
    await callback.answer(t("group.saved", language))


# process toggle category
@router.callback_query(F.data.startswith("toggle_cat_"))
async def process_toggle_category(
    callback: CallbackQuery, session: AsyncSession, bot: Bot
):
    language = telegram_language(callback.from_user.language_code)
    if not await check_bot_rate_limit(callback.from_user.id, "categories", 120, 3600):
        await callback.answer(t("group.too_many", language), show_alert=True)
        return
    if not await check_admin_permission(callback, bot):
        await callback.answer(t("group.admins_only", language), show_alert=True)
        return

    chat = await get_chat_by_telegram_id(session, callback.message.chat.id)
    if not chat:
        await callback.answer(t("group.not_registered", language), show_alert=True)
        return

    categories, _ = await load_category_selection(session, chat.id)
    category_id = int(callback.data.split("_")[2])
    enabled_ids = enabled_ids_from_markup(callback)
    if category_id in enabled_ids:
        enabled_ids.remove(category_id)
    else:
        enabled_ids.add(category_id)

    try:
        await callback.message.edit_reply_markup(
            reply_markup=get_category_settings_keyboard(
                categories, enabled_ids, language
            )
        )
    except Exception:
        pass

    await callback.answer()
