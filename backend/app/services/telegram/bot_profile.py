import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    MenuButtonWebApp,
    WebAppInfo,
)

from app.localization import t

logger = logging.getLogger(__name__)

# telegram shows the first entry to every language that has no own one
TELEGRAM_LANGUAGES = {None: "en", "ru": "ru", "kk": "kz"}
PRIVATE_COMMANDS = ("start", "link", "unlink")
GROUP_COMMANDS = ("events",)
GROUP_ADMIN_COMMANDS = ("events", "settings")


# in a group only the person who sends an ephemeral command sees it and the answer
def _commands(
    names: tuple[str, ...], language: str, *, is_ephemeral: bool = False
) -> list[BotCommand]:
    return [
        BotCommand(
            command=name,
            description=t(f"bot.command.{name}", language),
            is_ephemeral=is_ephemeral or None,
        )
        for name in names
    ]


UNLINK_PREFIX = "tgunlink:"


def unlink_button(identity_id: int, language: str) -> InlineKeyboardMarkup:
    button = InlineKeyboardButton(
        text=t("unlink.button", language),
        callback_data=f"{UNLINK_PREFIX}ask:{identity_id}",
    )
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def events_menu_button(miniapp_url: str, language: str) -> MenuButtonWebApp:
    return MenuButtonWebApp(
        text=t("start.menu", language), web_app=WebAppInfo(url=miniapp_url)
    )


# what telegram shows before the first message, kept in code so a new bot gets it too
async def update_bot_profile(bot: Bot, miniapp_url: str | None) -> None:
    try:
        for code, language in TELEGRAM_LANGUAGES.items():
            description = t("bot.description", language)
            # each setter has a daily limit, a restart must not use it up
            current = await bot.get_my_description(language_code=code)
            if current.description != description:
                await bot.set_my_description(
                    description=description, language_code=code
                )
            short = t("bot.short", language)
            current_short = await bot.get_my_short_description(language_code=code)
            if current_short.short_description != short:
                await bot.set_my_short_description(
                    short_description=short, language_code=code
                )
            await bot.set_my_commands(
                _commands(PRIVATE_COMMANDS, language),
                scope=BotCommandScopeAllPrivateChats(),
                language_code=code,
            )
            await bot.set_my_commands(
                _commands(GROUP_COMMANDS, language, is_ephemeral=True),
                scope=BotCommandScopeAllGroupChats(),
                language_code=code,
            )
            await bot.set_my_commands(
                _commands(GROUP_ADMIN_COMMANDS, language, is_ephemeral=True),
                scope=BotCommandScopeAllChatAdministrators(),
                language_code=code,
            )
        if miniapp_url:
            await bot.set_chat_menu_button(
                menu_button=events_menu_button(miniapp_url, "en")
            )
    except TelegramAPIError as error:
        logger.warning("bot profile not updated: %s", error)
