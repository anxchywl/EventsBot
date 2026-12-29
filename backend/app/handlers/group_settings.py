from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    EphemeralMessageParameters,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichMessage,
    Message,
    ReplyParameters,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.localization import t, telegram_language
from app.models.chat import Chat
from app.models.event import EventCategory
from app.services.accounts.users import upsert_user_from_telegram
from app.services.rate_limit import check_bot_rate_limit
from app.services.telegram.category_choice import (
    load_category_selection,
    pack_ids,
    save_category_selection,
    unpack_ids,
)
from app.services.telegram.chats import (
    get_chat_by_telegram_id,
    lock_chat,
    mark_set_up,
    register_chat,
)
from app.services.telegram.dashboard import (
    create_or_update_dashboard_message,
    dashboard_html,
    repost_dashboard,
)
from app.services.telegram.dashboard_view import SETTINGS_OPEN
from app.services.telegram.event_sync import sync_chat_cards
from app.services.telegram.group_admins import (
    GROUP_CHAT_TYPES,
    is_anonymous_admin,
    is_group_admin,
)

router = Router(name="group_settings")

TOGGLE = "gs:t:"
DONE = "gs:done:"
REPOST = "gs:repost"
REMOVE = "gs:remove"
PUBLIC_LISTS_PER_HOUR = 6
REPOSTS_PER_HOUR = 6


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def settings_text(chat: Chat, language: str) -> str:
    text = t("group.settings", language)
    if (chat.permissions_status or {}).get("can_pin_messages"):
        return text
    return f"{text}\n\n{t('group.pin_hint', language)}"


def settings_keyboard(
    categories: list[EventCategory], enabled_ids: set[int], language: str
) -> InlineKeyboardMarkup:
    chosen = pack_ids(enabled_ids)
    buttons = [
        _button(
            f"✓ {category.name}" if category.id in enabled_ids else category.name,
            f"{TOGGLE}{category.id}:{chosen}",
        )
        for category in categories
    ]
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    rows.append([_button(t("group.button.done", language), f"{DONE}{chosen}")])
    rows.append([_button(t("group.button.repost", language), REPOST)])
    rows.append([_button(t("group.button.remove", language), REMOVE)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _group(session: AsyncSession, bot: Bot, message: Message) -> Chat:
    user = None
    if message.from_user and not is_anonymous_admin(message):
        user = await upsert_user_from_telegram(session, message.from_user)
    await lock_chat(session, message.chat.id)
    chat = await get_chat_by_telegram_id(session, message.chat.id)
    if chat is None or chat.bot_id != bot.id:
        chat = await register_chat(
            session=session,
            telegram_chat=message.chat,
            created_by_user_id=user.id if user else None,
            bot_id=bot.id,
        )
    mark_set_up(chat)
    return chat


# a reply only the sender of an ephemeral command sees
def _only_for_sender(message: Message) -> dict:
    return {
        "chat_id": message.chat.id,
        "reply_parameters": ReplyParameters(
            ephemeral_message_id=message.ephemeral_message_id
        ),
        "ephemeral_message_parameters": EphemeralMessageParameters(
            receiver_user_id=message.from_user.id
        ),
    }


def _for_everybody(message: Message) -> dict:
    return {
        "chat_id": message.chat.id,
        "reply_parameters": ReplyParameters(
            message_id=message.message_id, allow_sending_without_reply=True
        ),
        "disable_notification": True,
    }


@router.message(Command("events"), F.chat.type.in_(GROUP_CHAT_TYPES))
async def handle_events_command(
    message: Message, bot: Bot, session: AsyncSession
) -> None:
    if message.ephemeral_message_id:
        target = _only_for_sender(message)
    elif await check_bot_rate_limit(
        message.chat.id, "public_list", PUBLIC_LISTS_PER_HOUR, 3600
    ):
        target = _for_everybody(message)
    else:
        return
    chat = await _group(session, bot, message)
    html = await dashboard_html(session, bot, chat, with_settings=False)
    await session.commit()
    await bot.send_rich_message(rich_message=InputRichMessage(html=html), **target)


@router.message(Command("settings"), F.chat.type.in_(GROUP_CHAT_TYPES))
async def handle_settings_command(
    message: Message, bot: Bot, session: AsyncSession
) -> None:
    anonymous = is_anonymous_admin(message)
    language = "en" if anonymous else _language(message)
    if not anonymous and not await is_group_admin(
        bot, message.chat, message.from_user.id
    ):
        if message.ephemeral_message_id:
            await bot.send_message(
                text=t("group.admins_only", language), **_only_for_sender(message)
            )
        return

    chat = await _group(session, bot, message)
    await session.commit()
    if message.ephemeral_message_id:
        categories, enabled_ids = await load_category_selection(session, chat.id)
        await bot.send_message(
            text=settings_text(chat, language),
            reply_markup=settings_keyboard(categories, enabled_ids, language),
            **_only_for_sender(message),
        )
        return
    # an app without ephemeral commands, the button opens the same settings
    await bot.send_message(
        text=t("group.open_settings", language),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [_button(t("group.button.settings", language), SETTINGS_OPEN)]
            ]
        ),
        **_for_everybody(message),
    )


def _language(event: Message | CallbackQuery) -> str:
    return telegram_language(getattr(event.from_user, "language_code", None))


# every press asks again who presses, someone may have lost the role since
async def _admin_chat(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> Chat | None:
    language = _language(callback)
    if callback.message is None:
        await callback.answer()
        return None
    if not await check_bot_rate_limit(callback.from_user.id, "settings", 120, 3600):
        await callback.answer(t("group.too_many", language), show_alert=True)
        return None
    if not await is_group_admin(bot, callback.message.chat, callback.from_user.id):
        await callback.answer(t("group.admins_only", language), show_alert=True)
        return None
    chat = await get_chat_by_telegram_id(session, callback.message.chat.id)
    if chat is None:
        await callback.answer(t("group.not_registered", language), show_alert=True)
    return chat


def _own_message(callback: CallbackQuery) -> dict | None:
    message_id = getattr(callback.message, "ephemeral_message_id", None)
    if not message_id:
        return None
    return {
        "chat_id": callback.message.chat.id,
        "receiver_user_id": callback.from_user.id,
        "ephemeral_message_id": message_id,
    }


async def _close(bot: Bot, callback: CallbackQuery) -> None:
    target = _own_message(callback)
    if target is None:
        return
    try:
        await bot.delete_ephemeral_message(**target)
    except TelegramAPIError:
        # telegram may have dropped it already
        return


@router.callback_query(F.data == SETTINGS_OPEN)
async def handle_open(callback: CallbackQuery, bot: Bot, session: AsyncSession) -> None:
    chat = await _admin_chat(callback, bot, session)
    if chat is None:
        return
    language = _language(callback)
    categories, enabled_ids = await load_category_selection(session, chat.id)
    await bot.send_message(
        chat_id=callback.message.chat.id,
        text=settings_text(chat, language),
        reply_markup=settings_keyboard(categories, enabled_ids, language),
        ephemeral_message_parameters=EphemeralMessageParameters(
            callback_query_id=callback.id
        ),
    )
    await callback.answer()


@router.callback_query(F.data.startswith(TOGGLE))
async def handle_toggle(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> None:
    chat = await _admin_chat(callback, bot, session)
    if chat is None:
        return
    category_id, _, chosen = callback.data.removeprefix(TOGGLE).partition(":")
    enabled_ids = unpack_ids(chosen) ^ {int(category_id)}
    categories, _ = await load_category_selection(session, chat.id)
    target = _own_message(callback)
    if target is not None:
        await bot.edit_ephemeral_message_reply_markup(
            reply_markup=settings_keyboard(
                categories, enabled_ids, _language(callback)
            ),
            **target,
        )
    await callback.answer()


@router.callback_query(F.data.startswith(DONE))
async def handle_done(callback: CallbackQuery, bot: Bot, session: AsyncSession) -> None:
    chat = await _admin_chat(callback, bot, session)
    if chat is None:
        return
    categories, old_ids = await load_category_selection(session, chat.id)
    enabled_ids = unpack_ids(callback.data.removeprefix(DONE))
    if enabled_ids != old_ids:
        await save_category_selection(session, chat.id, enabled_ids, categories)
        await sync_chat_cards(session, chat.id, old_ids ^ enabled_ids)
        await session.commit()
        await create_or_update_dashboard_message(session=session, bot=bot, chat=chat)
        await session.commit()
    await _close(bot, callback)
    await callback.answer(t("group.saved", _language(callback)))


@router.callback_query(F.data == REPOST)
async def handle_repost(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> None:
    chat = await _admin_chat(callback, bot, session)
    if chat is None:
        return
    if not await check_bot_rate_limit(
        chat.telegram_chat_id, "repost", REPOSTS_PER_HOUR, 3600
    ):
        await callback.answer(t("group.too_many", _language(callback)), show_alert=True)
        return
    await repost_dashboard(session, bot, chat)
    await session.commit()
    await _close(bot, callback)
    await callback.answer()


@router.callback_query(F.data == REMOVE)
async def handle_how_to_remove(callback: CallbackQuery) -> None:
    await callback.answer(t("group.remove", _language(callback)), show_alert=True)
