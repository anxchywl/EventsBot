from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart, StateFilter
from aiogram.filters import Filter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    MenuButtonWebApp,
    ReplyKeyboardRemove,
    WebAppInfo,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.handlers.message_cleanup import delete_messages_fast
from app.services.rate_limit import check_bot_rate_limit
from app.services.accounts.users import upsert_user_from_telegram

router = Router(name="start")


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


# tracks the last welcome message id for each user so it can be cleanly replaced
# bounded to avoid unbounded memory growth under long-running deployments
last_welcome_messages: dict[int, int] = {}
_MAX_WELCOME_CACHE = 5000


# send main menu
async def send_main_menu(
    message: Message, session: AsyncSession, state: FSMContext | None = None
) -> None:
    if not await check_bot_rate_limit(message.from_user.id, "start", 20, 60):
        return
    user = await upsert_user_from_telegram(session, message.from_user)
    settings = get_settings()

    # set chat menu button to default base mini app url
    if settings.miniapp_base_url:
        try:
            await message.bot.set_chat_menu_button(
                chat_id=message.chat.id,
                menu_button=MenuButtonWebApp(
                    text="Launch App", web_app=WebAppInfo(url=settings.miniapp_base_url)
                ),
            )
        except Exception as e:
            import logging

            logging.error(f"Failed to set default chat menu button: {e}")

    # telegram keeps old reply keyboards unless they are explicitly removed
    msg = await message.answer(
        "Welcome to NU Events Bot. I am here to help you stay updated with university life. "
        "Press the Launch App button to see the latest events in the Mini App.",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown",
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

    sent = await message.answer(
        "Press the Launch App button to continue in the Mini App.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await state.update_data(
        main_menu_warning_ids=[message.message_id, sent.message_id],
    )
