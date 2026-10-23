import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.handlers.categories import (
    check_admin_permission,
    load_category_selection,
    show_category_chooser_message,
)
from app.localization import t, telegram_language
from app.models.chat import Chat
from app.services.chats import (
    get_chat_by_telegram_id,
    lock_chat,
    migrate_chat,
    permissions_from_chat_member,
    register_chat,
    sync_chat_telegram_metadata,
)
from app.services.dashboard import create_or_update_dashboard_message
from app.services.rate_limit import check_bot_rate_limit
from app.services.telegram_links import ADD_TO_GROUP_PAYLOAD
from app.services.users import upsert_user_from_telegram

router = Router(name="group_setup")
logger = logging.getLogger(__name__)

GROUP_CHAT_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
PRESENT_STATUSES = {
    ChatMemberStatus.MEMBER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.RESTRICTED,
}
CALLBACK_PREFIX = "gs:"
CHECK = f"{CALLBACK_PREFIX}check"
CATEGORIES = f"{CALLBACK_PREFIX}cats"
DASHBOARD = f"{CALLBACK_PREFIX}dash"
REMOVE = f"{CALLBACK_PREFIX}remove"
# bounds welcome posts when a bot is added and removed over and over
PANELS_PER_HOUR = 5
TELEGRAM_FAILURES = (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter)


def _language(user) -> str:
    return telegram_language(getattr(user, "language_code", None))


def _rights_ready(chat: Chat) -> bool:
    return bool((chat.permissions_status or {}).get("required_granted"))


def setup_text(chat: Chat, language: str) -> str:
    permissions = chat.permissions_status or {}

    def state(key: str) -> str:
        return t(
            "group.right.on" if permissions.get(key) else "group.right.off", language
        )

    rights = t(
        "group.rights",
        language,
        delete=state("can_delete_messages"),
        pin=state("can_pin_messages"),
    )
    if not _rights_ready(chat):
        step = t("group.missing", language)
    elif chat.categories_selected:
        step = t("group.ready", language)
    else:
        step = t("group.next", language)
    parts = [
        t("group.intro", language),
        t("group.privacy", language),
        rights,
        step,
        f"<i>{t('group.admins_note', language)}</i>",
    ]
    return "\n\n".join(parts)


def setup_keyboard(chat: Chat, language: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if not _rights_ready(chat):
        rows.append([_button("group.button.check", CHECK, language)])
    else:
        rows.append([_button("group.button.categories", CATEGORIES, language)])
        if chat.categories_selected:
            rows.append([_button("group.button.dashboard", DASHBOARD, language)])
    rows.append([_button("group.button.remove", REMOVE, language)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _button(key: str, data: str, language: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=t(key, language), callback_data=data)


# edits the panel in place so a re-added bot or a rights change never stacks messages
async def show_setup_panel(bot: Bot, chat: Chat, language: str) -> None:
    text = setup_text(chat, language)
    markup = setup_keyboard(chat, language)
    if chat.setup_message_id:
        try:
            await bot.edit_message_text(
                chat_id=chat.telegram_chat_id,
                message_id=chat.setup_message_id,
                text=text,
                reply_markup=markup,
                parse_mode="HTML",
            )
            return
        except TelegramAPIError as exc:
            if "message is not modified" in str(exc).lower():
                return
    sent = await bot.send_message(
        chat_id=chat.telegram_chat_id,
        text=text,
        reply_markup=markup,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )
    chat.setup_message_id = sent.message_id


async def _delete_quietly(bot: Bot, chat_id: int, message_id: int | None) -> None:
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except TelegramAPIError as exc:
        logger.info("could not delete message %s in %s: %s", message_id, chat_id, exc)


def _is_anonymous_admin(message: Message) -> bool:
    sender_chat = message.sender_chat
    return sender_chat is not None and sender_chat.id == message.chat.id


async def _post_panel(bot: Bot, chat: Chat, language: str) -> None:
    try:
        await show_setup_panel(bot, chat, language)
    except TELEGRAM_FAILURES as exc:
        logger.warning("setup panel not posted in %s: %s", chat.telegram_chat_id, exc)


async def _present_chat(
    session: AsyncSession, bot: Bot, update: ChatMemberUpdated
) -> tuple[Chat, bool]:
    user = None
    if update.from_user:
        user = await upsert_user_from_telegram(session, update.from_user)
    await lock_chat(session, update.chat.id)
    chat = await get_chat_by_telegram_id(session, update.chat.id)
    existed = chat is not None
    if chat is None:
        chat = await register_chat(
            session=session,
            telegram_chat=update.chat,
            created_by_user_id=user.id if user else None,
            bot_id=bot.id,
        )
        chat.registration_status = "pending_permissions"
    await sync_chat_telegram_metadata(session, bot, chat, telegram_chat=update.chat)
    chat_type = getattr(update.chat.type, "value", update.chat.type)
    chat.permissions_status = permissions_from_chat_member(
        update.new_chat_member, chat_type
    )
    return chat, existed


# handles the bot being added, re-added or given different rights
@router.my_chat_member(F.new_chat_member.status.in_(PRESENT_STATUSES))
async def handle_bot_present(
    update: ChatMemberUpdated, bot: Bot, session: AsyncSession
) -> None:
    # a channel panel would reach every subscriber, so channels are only recorded
    is_channel = update.chat.type == ChatType.CHANNEL
    if update.chat.type not in GROUP_CHAT_TYPES and not is_channel:
        return

    chat, existed = await _present_chat(session, bot, update)
    # removal deletes the row, so a surviving set-up row is a rights change or a migration
    set_up = existed and chat.categories_selected and _rights_ready(chat)
    if is_channel or set_up:
        await session.commit()
        return

    if chat.setup_message_id is None and not await check_bot_rate_limit(
        update.chat.id, "group_panel", PANELS_PER_HOUR, 3600
    ):
        await session.commit()
        return

    await _post_panel(bot, chat, _language(update.from_user))
    await session.commit()


# the startgroup link also posts /start, the membership update already greets
@router.message(
    CommandStart(deep_link=True, magic=F.args == ADD_TO_GROUP_PAYLOAD),
    F.chat.type.in_(GROUP_CHAT_TYPES),
)
async def handle_group_start_link(message: Message, bot: Bot) -> None:
    await _delete_quietly(bot, message.chat.id, message.message_id)


# reopens the setup panel for a group admin
@router.message(Command("settings", "start"), F.chat.type.in_(GROUP_CHAT_TYPES))
async def handle_group_settings(
    message: Message, bot: Bot, session: AsyncSession
) -> None:
    anonymous = _is_anonymous_admin(message)
    if not anonymous and not await check_admin_permission(message, bot):
        return

    user = None
    if not anonymous:
        user = await upsert_user_from_telegram(session, message.from_user)
    await lock_chat(session, message.chat.id)
    chat = await get_chat_by_telegram_id(session, message.chat.id)
    if chat is None:
        chat = await register_chat(
            session=session,
            telegram_chat=message.chat,
            created_by_user_id=user.id if user else None,
            bot_id=bot.id,
        )
    await sync_chat_telegram_metadata(session, bot, chat, telegram_chat=message.chat)

    previous_panel = chat.setup_message_id
    chat.setup_message_id = None
    language = "en" if anonymous else _language(message.from_user)
    await _post_panel(bot, chat, language)
    await session.commit()

    await _delete_quietly(bot, message.chat.id, previous_panel)
    await _delete_quietly(bot, message.chat.id, message.message_id)


async def _admin_chat(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> Chat | None:
    language = _language(callback.from_user)
    if not await check_admin_permission(callback, bot):
        await callback.answer(t("group.admins_only", language), show_alert=True)
        return None

    chat = await get_chat_by_telegram_id(session, callback.message.chat.id)
    if chat is None:
        await callback.answer(t("group.not_registered", language), show_alert=True)
    return chat


@router.callback_query(F.data == CHECK)
async def handle_check_rights(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> None:
    chat = await _admin_chat(callback, bot, session)
    if chat is None:
        return

    language = _language(callback.from_user)
    try:
        member = await bot.get_chat_member(chat.telegram_chat_id, bot.id)
    except TELEGRAM_FAILURES as exc:
        logger.warning("rights check failed in %s: %s", chat.telegram_chat_id, exc)
        await callback.answer(t("group.check_failed", language), show_alert=True)
        return
    chat.permissions_status = permissions_from_chat_member(member, chat.chat_type)
    chat.setup_message_id = callback.message.message_id
    await _post_panel(bot, chat, language)
    await session.commit()

    if _rights_ready(chat):
        await callback.answer()
    else:
        await callback.answer(t("group.needs_delete", language), show_alert=True)


@router.callback_query(F.data == CATEGORIES)
async def handle_choose_categories(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> None:
    chat = await _admin_chat(callback, bot, session)
    if chat is None:
        return

    language = _language(callback.from_user)
    if not _rights_ready(chat):
        await callback.answer(t("group.needs_delete", language), show_alert=True)
        return

    categories, enabled_ids = await load_category_selection(session, chat.id)
    await show_category_chooser_message(
        bot=bot,
        chat_id=chat.telegram_chat_id,
        message_id=callback.message.message_id,
        categories=categories,
        enabled_ids=enabled_ids,
        language=language,
    )
    chat.setup_message_id = callback.message.message_id
    await session.commit()
    await callback.answer()


@router.callback_query(F.data == DASHBOARD)
async def handle_recreate_dashboard(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> None:
    chat = await _admin_chat(callback, bot, session)
    if chat is None:
        return

    await create_or_update_dashboard_message(session=session, bot=bot, chat=chat)
    chat.setup_message_id = None
    await session.commit()
    await _delete_quietly(bot, chat.telegram_chat_id, callback.message.message_id)
    await callback.answer(t("group.dashboard_updated", _language(callback.from_user)))


@router.callback_query(F.data == REMOVE)
async def handle_how_to_remove(callback: CallbackQuery) -> None:
    await callback.answer(
        t("group.remove", _language(callback.from_user)), show_alert=True
    )


# telegram tells the old group and the new supergroup, whichever lands first moves the data
@router.message(F.migrate_to_chat_id)
async def handle_migrated_away(
    message: Message, bot: Bot, session: AsyncSession
) -> None:
    new_id = message.migrate_to_chat_id
    _, orphan_panel = await migrate_chat(session, message.chat.id, new_id)
    await session.commit()
    await _delete_quietly(bot, new_id, orphan_panel)


@router.message(F.migrate_from_chat_id)
async def handle_migrated_here(
    message: Message, bot: Bot, session: AsyncSession
) -> None:
    chat, orphan_panel = await migrate_chat(
        session, message.migrate_from_chat_id, message.chat.id
    )
    if chat is None:
        return

    await sync_chat_telegram_metadata(session, bot, chat, telegram_chat=message.chat)
    language = _language(message.from_user)
    if not (chat.categories_selected and _rights_ready(chat)):
        await _post_panel(bot, chat, language)
        await session.commit()
        await _delete_quietly(bot, chat.telegram_chat_id, orphan_panel)
        return

    await create_or_update_dashboard_message(session=session, bot=bot, chat=chat)
    await session.commit()
    await _delete_quietly(bot, chat.telegram_chat_id, orphan_panel)
    await bot.send_message(
        chat_id=chat.telegram_chat_id,
        text=t("group.migrated", language),
        disable_notification=True,
    )
