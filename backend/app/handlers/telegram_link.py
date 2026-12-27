from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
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
from app.localization import t, telegram_language
from app.models.identity import UserIdentity
from app.services.accounts.telegram_account_links import (
    LinkOutcome,
    LinkPayload,
    LinkPreview,
    UnlinkOutcome,
    link_telegram,
    linked_identity,
    mask_email,
    peek_link,
    plain_name,
    preview_link,
    take_link,
    unlink_telegram,
)

router = Router(name="telegram_link")

LINK_PREFIX = "link_"
CALLBACK_PREFIX = "tglink:"
UNLINK_PREFIX = "tgunlink:"

Reply = tuple[str, InlineKeyboardMarkup | None]


def _keyboard(*buttons: tuple[str, str]) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(text=text, callback_data=data) for text, data in buttons
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row])


def _question(payload: LinkPayload, preview: LinkPreview, language: str) -> str:
    parts = [plain_name(payload.name), mask_email(payload.email)]
    account = ", ".join(escape(part) for part in parts if part)
    lines = [
        t("link.question", language, account=account)
        if account
        else t("link.question.unnamed", language),
        t("link.warning", language),
        t("link.shared", language),
    ]
    if preview.joined_events:
        lines.append(t("link.joined", language, count=preview.joined_events))
    return "\n\n".join(lines)


def _unlink_question(identity_id: int, language: str) -> Reply:
    return t("unlink.question", language), _keyboard(
        (t("unlink.button", language), f"{UNLINK_PREFIX}y:{identity_id}"),
        (t("link.button.cancel", language), f"{UNLINK_PREFIX}n:{identity_id}"),
    )


@router.message(
    CommandStart(deep_link=True, magic=F.args.startswith(LINK_PREFIX)),
    F.chat.type == "private",
)
async def handle_link_start(
    message: Message, command: CommandObject, session: AsyncSession
) -> None:
    if message.from_user is None:
        return
    language = telegram_language(message.from_user.language_code)
    code = (command.args or "").removeprefix(LINK_PREFIX)
    payload = await peek_link(get_redis(), code)
    if payload is None:
        await message.answer(t("link.expired", language))
        return
    preview = await preview_link(
        session, payload=payload, telegram_id=message.from_user.id
    )
    if preview.obstacle is not None:
        await message.answer(t(f"link.{preview.obstacle.value}", language))
        return
    await message.answer(
        _question(payload, preview, language),
        parse_mode="HTML",
        reply_markup=_keyboard(
            (t("link.button.link", language), f"{CALLBACK_PREFIX}y:{code}"),
            (t("link.button.cancel", language), f"{CALLBACK_PREFIX}n:{code}"),
        ),
    )


async def _confirm_link(
    callback: CallbackQuery, session: AsyncSession, code: str, language: str
) -> Reply:
    payload = await take_link(get_redis(), code)
    if payload is None:
        return t("link.expired", language), None
    try:
        outcome = await link_telegram(
            session, payload=payload, telegram_user=callback.from_user
        )
        await session.commit()
    except DBAPIError:
        await session.rollback()
        return t("link.failed", language), None
    text = t(f"link.{outcome.value}", language)
    identity = (
        await linked_identity(session, callback.from_user.id)
        if outcome is LinkOutcome.LINKED
        else None
    )
    if identity is None:
        return text, None
    return text, _keyboard(
        (t("unlink.button", language), f"{UNLINK_PREFIX}ask:{identity.id}")
    )


async def _show(callback: CallbackQuery, reply: Reply) -> None:
    text, markup = reply
    message = callback.message
    if message is not None and not isinstance(message, InaccessibleMessage):
        await message.edit_text(text, reply_markup=markup)
    elif callback.bot is not None:
        await callback.bot.send_message(
            callback.from_user.id, text, reply_markup=markup
        )


@router.callback_query(F.data.startswith(CALLBACK_PREFIX))
async def handle_link_choice(callback: CallbackQuery, session: AsyncSession) -> None:
    language = telegram_language(callback.from_user.language_code)
    try:
        choice, _, code = (
            (callback.data or "").removeprefix(CALLBACK_PREFIX).partition(":")
        )
        if choice == "y":
            reply = await _confirm_link(callback, session, code, language)
        else:
            await take_link(get_redis(), code)
            reply = t("link.cancelled", language), None
        await _show(callback, reply)
    finally:
        await callback.answer()


@router.message(Command("unlink"), F.chat.type == "private")
async def handle_unlink_command(message: Message, session: AsyncSession) -> None:
    if message.from_user is None:
        return
    language = telegram_language(message.from_user.language_code)
    identity = await linked_identity(session, message.from_user.id)
    if identity is None:
        await message.answer(t("unlink.not_linked", language))
        return
    text, markup = _unlink_question(identity.id, language)
    await message.answer(text, reply_markup=markup)


async def _confirm_unlink(
    callback: CallbackQuery, session: AsyncSession, identity: UserIdentity
) -> UnlinkOutcome | None:
    try:
        outcome = await unlink_telegram(
            session,
            issuer=identity.provider_issuer,
            subject=identity.provider_subject,
            telegram_id=callback.from_user.id,
        )
        await session.commit()
    except DBAPIError:
        await session.rollback()
        return None
    return outcome


# the button names one link, so an old message cannot undo a newer one
async def _unlink_reply(
    callback: CallbackQuery, session: AsyncSession, language: str
) -> Reply:
    choice, _, value = (callback.data or "").removeprefix(UNLINK_PREFIX).partition(":")
    identity = await linked_identity(session, callback.from_user.id)
    if identity is None or str(identity.id) != value:
        return t("unlink.old_button", language), None
    if choice == "ask":
        return _unlink_question(identity.id, language)
    if choice != "y":
        return t("unlink.cancelled", language), None
    outcome = await _confirm_unlink(callback, session, identity)
    if outcome is None:
        return t("unlink.failed", language), None
    return t(f"unlink.{outcome.value}", language), None


@router.callback_query(F.data.startswith(UNLINK_PREFIX))
async def handle_unlink_choice(callback: CallbackQuery, session: AsyncSession) -> None:
    language = telegram_language(callback.from_user.language_code)
    try:
        await _show(callback, await _unlink_reply(callback, session, language))
    finally:
        await callback.answer()
