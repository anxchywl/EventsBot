from html import escape

from aiogram import F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InaccessibleMessage,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.redis import get_redis
from app.services.telegram_account_links import (
    LinkOutcome,
    attach_identity,
    mask_email,
    peek_link,
    take_link,
)
from app.services.users import upsert_user_from_telegram

router = Router(name="telegram_link")

LINK_PREFIX = "link_"
CALLBACK_PREFIX = "tglink:"

EXPIRED_TEXT = "This link has expired. Open NUmer and try again."
FAILED_TEXT = "Something went wrong and nothing was linked. Try again from NUmer."
CANCELLED_TEXT = "Not linked."
OUTCOME_TEXT = {
    LinkOutcome.LINKED: "Linked. Your events now show in NUmer.",
    LinkOutcome.ALREADY_LINKED: (
        "This Telegram account is already linked to this NUmer account."
    ),
    LinkOutcome.CONTENT_CONFLICT: (
        "This NUmer account already has its own events, favourites or comments "
        "here, so it was not linked. Your Telegram account is unchanged."
    ),
    LinkOutcome.TAKEN: (
        "This Telegram account is already linked to another NUmer account."
    ),
    LinkOutcome.ACCOUNT_DELETED: (
        "This NUmer account was deleted, so it was not linked. "
        "Your Telegram account is unchanged."
    ),
}


def _confirm_text(email: str | None) -> str:
    masked = mask_email(email)
    if masked is None:
        return "Link this Telegram account to your NUmer account?"
    return f"Link this Telegram account to the NUmer account {escape(masked)}?"


def _confirm_keyboard(code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Link", callback_data=f"{CALLBACK_PREFIX}y:{code}"
                ),
                InlineKeyboardButton(
                    text="Cancel", callback_data=f"{CALLBACK_PREFIX}n:{code}"
                ),
            ]
        ]
    )


@router.message(
    CommandStart(deep_link=True, magic=F.args.startswith(LINK_PREFIX)),
    F.chat.type == "private",
)
async def handle_link_start(message: Message, command: CommandObject) -> None:
    code = (command.args or "").removeprefix(LINK_PREFIX)
    payload = await peek_link(get_redis(), code)
    if payload is None:
        await message.answer(EXPIRED_TEXT)
        return
    await message.answer(
        _confirm_text(payload.email), reply_markup=_confirm_keyboard(code)
    )


async def _confirm_link(
    callback: CallbackQuery, session: AsyncSession, code: str
) -> str:
    payload = await take_link(get_redis(), code)
    if payload is None:
        return EXPIRED_TEXT
    try:
        user = await upsert_user_from_telegram(session, callback.from_user)
        outcome = await attach_identity(session, telegram_user=user, payload=payload)
        await session.commit()
    except DBAPIError:
        await session.rollback()
        return FAILED_TEXT
    return OUTCOME_TEXT[outcome]


@router.callback_query(F.data.startswith(CALLBACK_PREFIX))
async def handle_link_choice(callback: CallbackQuery, session: AsyncSession) -> None:
    try:
        choice, _, code = (
            (callback.data or "").removeprefix(CALLBACK_PREFIX).partition(":")
        )
        if choice == "y":
            text = await _confirm_link(callback, session, code)
        else:
            await take_link(get_redis(), code)
            text = CANCELLED_TEXT
        message = callback.message
        if message is not None and not isinstance(message, InaccessibleMessage):
            await message.edit_text(text)
    finally:
        await callback.answer()
