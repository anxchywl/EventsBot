import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.filters import Filter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.redis import get_redis
from app.services.accounts.telegram_account_links import create_offer_url
from app.handlers.message_cleanup import delete_messages_fast
from app.localization import t, telegram_language
from app.services.rate_limit import check_bot_rate_limit
from app.services.accounts.telegram_links import build_add_to_group_link
from app.services.accounts.users import upsert_user_from_telegram
from app.services.telegram.bot_profile import events_menu_button

router = Router(name="start")
logger = logging.getLogger(__name__)


# filter main menu active callbacks
class MainMenuActiveFilter(Filter):
    async def __call__(self, message: Message, state: FSMContext) -> bool:
        data = await state.get_data()
        return data.get("main_menu_active") is True


# handles global back to menu message
@router.message(F.text == "Back to Menu", F.chat.type == "private")
async def handle_back_to_menu(
    message: Message, session: AsyncSession, state: FSMContext
) -> None:
    await _cleanup_menu_messages(message, state, extra_ids=[message.message_id])
    await state.clear()
    await send_main_menu(message, session, state)


# opens an event from dashboard deep links
@router.message(CommandStart(deep_link=True), F.chat.type == "private")
async def handle_event_deep_link(
    message: Message,
    command: CommandObject,
    bot: Bot,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    await state.clear()

    payload = command.args or ""
    if not payload.startswith("event_"):
        await send_main_menu(message, session, state)
        return

    from app.handlers.event_pages import send_event_page_from_token

    await send_event_page_from_token(
        message,
        session,
        bot,
        public_token=payload.removeprefix("event_"),
        source="deep_link",
    )


# handles the private start command
@router.message(CommandStart(), F.chat.type == "private")
async def handle_start(
    message: Message, session: AsyncSession, state: FSMContext
) -> None:
    await state.clear()
    await send_main_menu(message, session, state)


@router.message(Command("link"), F.chat.type == "private")
async def handle_link_command(
    message: Message, session: AsyncSession, state: FSMContext
) -> None:
    await state.clear()
    await send_main_menu(message, session, state, link_command=True)


last_welcome_messages: dict[int, int] = {}
_MAX_WELCOME_CACHE = 5000


def start_keyboard(
    miniapp_url: str | None,
    bot_username: str | None,
    language: str,
    offer_url: str | None = None,
) -> InlineKeyboardMarkup | None:
    rows = []
    if offer_url:
        rows.append(
            [InlineKeyboardButton(text=t("start.button.link", language), url=offer_url)]
        )
    if miniapp_url:
        rows.append(
            [
                InlineKeyboardButton(
                    text=t("start.button.open", language),
                    web_app=WebAppInfo(url=miniapp_url),
                )
            ]
        )
    group_link = build_add_to_group_link(bot_username=bot_username)
    if group_link:
        rows.append(
            [
                InlineKeyboardButton(
                    text=t("start.button.group", language), url=group_link
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def send_main_menu(
    message: Message,
    session: AsyncSession,
    state: FSMContext | None = None,
    *,
    link_command: bool = False,
) -> None:
    if not await check_bot_rate_limit(message.from_user.id, "start", 20, 60):
        return
    user = await upsert_user_from_telegram(session, message.from_user)
    language = telegram_language(message.from_user.language_code)
    if link_command and user.has_identity:
        await message.answer(t("link.already_linked", language))
        return
    miniapp_url = get_settings().miniapp_base_url
    offer_url = (
        None
        if user.has_identity
        else await create_offer_url(get_redis(), message.from_user)
    )

    # an event page points the menu button of this chat at that event
    if miniapp_url:
        try:
            await message.bot.set_chat_menu_button(
                chat_id=message.chat.id,
                menu_button=events_menu_button(miniapp_url, language),
            )
        except TelegramAPIError as error:
            logger.warning("chat menu button not set: %s", error)

    me = await message.bot.me()
    msg = await message.answer(
        t("start.welcome" if user.has_identity else "start.link_required", language),
        reply_markup=start_keyboard(miniapp_url, me.username, language, offer_url),
    )
    if len(last_welcome_messages) >= _MAX_WELCOME_CACHE:
        try:
            oldest_key = next(iter(last_welcome_messages))
            last_welcome_messages.pop(oldest_key, None)
        except StopIteration:
            pass
    last_welcome_messages[user.telegram_id] = msg.message_id
    if state is not None:
        await state.update_data(main_menu_active=True, main_menu_warning_ids=[])


# cleanup menu messages
async def _cleanup_menu_messages(
    message: Message,
    state: FSMContext,
    *,
    extra_ids: list[int | None] | None = None,
) -> None:
    data = await state.get_data()
    welcome_id = last_welcome_messages.pop(message.from_user.id, None)
    warning_ids = data.get("main_menu_warning_ids") or []
    await delete_messages_fast(
        message.bot,
        message.chat.id,
        [welcome_id, *warning_ids, *(extra_ids or [])],
    )


@router.message(
    StateFilter(None),
    MainMenuActiveFilter(),
    F.chat.type == "private",
    F.text,
    ~F.text.in_({"Back to Menu"}),
)
# handle main menu unknown text
async def handle_main_menu_unknown_text(
    message: Message, session: AsyncSession, state: FSMContext
) -> None:
    data = await state.get_data()
    warning_ids = data.get("main_menu_warning_ids") or []
    if warning_ids:
        await delete_messages_fast(message.bot, message.chat.id, warning_ids)

    language = telegram_language(message.from_user.language_code)
    me = await message.bot.me()
    sent = await message.answer(
        t("start.hint", language),
        reply_markup=start_keyboard(
            get_settings().miniapp_base_url, me.username, language
        ),
    )
    await state.update_data(
        main_menu_warning_ids=[message.message_id, sent.message_id],
    )
