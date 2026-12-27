from __future__ import annotations

import html

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, ForceReply, InaccessibleMessage, Message
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.localization import t, telegram_language
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.moderation import ModerationLog
from app.models.user import User
from app.services.catalog.events import get_event_by_id, get_pending_events
from app.services.rate_limit import check_bot_rate_limit
from app.services.catalog.review import (
    APPROVE,
    CALLBACK_PREFIX,
    CHANGES,
    REJECT,
    find_moderator,
    is_waiting,
    review_stamp,
    send_review_card,
)
from app.web.errors import ApiError
from app.web.routers.flutter_events import moderate_event
from app.web.schemas import FlutterEventStatusUpdate

router = Router(name="review")

COMMENT_LIMIT = 500
CARDS_AT_ONCE = 10
STATUS_OF = {
    APPROVE: EventStatus.APPROVED.value,
    CHANGES: EventStatus.NEEDS_CHANGES.value,
    REJECT: EventStatus.REJECTED.value,
}


class ReviewState(StatesGroup):
    comment = State()


@router.message(Command("moderate"), F.chat.type == ChatType.PRIVATE)
async def list_requests(message: Message, session: AsyncSession, bot: Bot) -> None:
    user = await find_moderator(session, message.from_user.id)
    if user is None:
        return
    if not await check_bot_rate_limit(user.telegram_id, "review_list", 10, 60):
        return
    waiting = [
        event for event in await get_pending_events(session) if is_waiting(event)
    ]
    if not waiting:
        await message.answer(t("review.none", telegram_language(user.language_code)))
    for event in waiting[:CARDS_AT_ONCE]:
        await send_review_card(bot, user, event)


async def _who_decided(session: AsyncSession, event_id: int) -> str | None:
    entry = await session.scalar(
        select(ModerationLog)
        .where(ModerationLog.event_id == event_id)
        .options(selectinload(ModerationLog.actor))
        .order_by(ModerationLog.id.desc())
        .limit(1)
    )
    return entry.actor.first_name if entry and entry.actor else None


async def _decided_text(session: AsyncSession, event: Event | None, language: str):
    if event is None or event.status not in STATUS_OF.values():
        return t("review.gone", language)
    outcome = t(f"review.done.{event.status}", language)
    name = await _who_decided(session, event.id)
    return f"{outcome} · {name}" if name else outcome


async def _decide(
    session: AsyncSession, user: User, event_id: int, action: str, comment: str | None
) -> str:
    language = telegram_language(user.language_code)
    try:
        await moderate_event(
            event_id,
            FlutterEventStatusUpdate(status=STATUS_OF[action], comment=comment),
            user,
            session,
        )
    except ApiError as exc:
        await session.rollback()
        return t(f"review.refused.{exc.code}", language)
    except HTTPException as exc:
        await session.rollback()
        return html.escape(str(exc.detail))
    return t(f"review.done.{STATUS_OF[action]}", language)


async def _drop_buttons(message: Message) -> None:
    if message.reply_markup is not None:
        await message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith(CALLBACK_PREFIX))
async def press(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, bot: Bot
) -> None:
    language = telegram_language(callback.from_user.language_code)
    message = callback.message
    user = await find_moderator(session, callback.from_user.id)
    if user is None or message is None or isinstance(message, InaccessibleMessage):
        await callback.answer(t("review.denied", language), show_alert=True)
        return
    if not await check_bot_rate_limit(user.telegram_id, "moderation", 120, 3600):
        await callback.answer(t("review.slow", language), show_alert=True)
        return
    action, event_id, stamp = callback.data.removeprefix(CALLBACK_PREFIX).split(":")
    event = await get_event_by_id(session, int(event_id))
    if event is None or not is_waiting(event):
        await callback.answer(
            (await _decided_text(session, event, language))[:200], show_alert=True
        )
        await _drop_buttons(message)
        return
    if review_stamp(event) != stamp:
        await callback.answer(t("review.changed", language), show_alert=True)
        await _drop_buttons(message)
        await send_review_card(bot, user, event)
        return
    if action == APPROVE:
        await callback.answer()
        result = await _decide(session, user, event.id, action, None)
        await message.reply(result)
        event = await get_event_by_id(session, int(event_id))
        # a refusal leaves the request open, so its buttons stay
        if event is None or not is_waiting(event):
            await _drop_buttons(message)
        return
    await callback.answer()
    prompt = await message.reply(
        t(f"review.ask.{action}", language), reply_markup=ForceReply()
    )
    await state.set_state(ReviewState.comment)
    await state.set_data(
        {
            "action": action,
            "event_id": event.id,
            "stamp": stamp,
            "prompt_id": prompt.message_id,
            "card_id": message.message_id,
        }
    )


# only a reply to the question counts, other messages stay what they are
@router.message(ReviewState.comment, F.reply_to_message, F.text)
async def take_comment(
    message: Message, state: FSMContext, session: AsyncSession, bot: Bot
) -> None:
    asked = await state.get_data()
    if message.reply_to_message.message_id != asked["prompt_id"]:
        return
    user = await find_moderator(session, message.from_user.id)
    language = telegram_language(message.from_user.language_code)
    if user is None:
        await state.clear()
        await message.reply(t("review.denied", language))
        return
    comment = message.text.strip()
    if not comment or len(comment) > COMMENT_LIMIT:
        await message.reply(t("review.long", language, limit=COMMENT_LIMIT))
        return
    await state.clear()
    event = await get_event_by_id(session, asked["event_id"])
    if event is None or not is_waiting(event):
        text = html.escape(await _decided_text(session, event, language))
    elif review_stamp(event) != asked["stamp"]:
        await message.reply(t("review.changed", language))
        await send_review_card(bot, user, event)
        return
    else:
        text = await _decide(session, user, event.id, asked["action"], comment)
    await message.reply(text)
    await bot.edit_message_reply_markup(
        chat_id=message.chat.id, message_id=asked["card_id"], reply_markup=None
    )
