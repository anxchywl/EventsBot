from __future__ import annotations

import html
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    EphemeralMessageParameters,
    InputMediaPhoto,
    InputRichMessage,
    InputRichMessageMedia,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.localization import t, telegram_language
from app.models.event import Event
from app.services.accounts.telegram_links import build_event_deep_link
from app.services.catalog.analytics import record_event_action
from app.services.catalog.events import get_available_event_by_public_token
from app.services.reminders import event_start
from app.services.telegram.dashboard_view import CARD_PREFIX
from app.services.telegram.event_cards import build_event_link

router = Router(name="dashboard_events")
logger = logging.getLogger(__name__)

# a longer description is folded, the card stays one screen high
OPEN_DESCRIPTION = 280


# the card only the person who pressed the title sees, in their own language
def render_event_card(
    event: Event,
    *,
    bot_username: str | None,
    language: str,
    with_picture: bool = True,
) -> InputRichMessage:
    picture = event.poster_file_id if with_picture else None
    start = event_start(event)
    fallback = start.strftime("%d.%m.%Y %H:%M")
    when = f'<tg-time unix="{int(start.timestamp())}" format="wDt">{fallback}</tg-time>'
    description = html.escape(event.description or "").strip().replace("\n", "<br>")
    folded = " expandable" if len(event.description or "") > OPEN_DESCRIPTION else ""
    parts = [
        '<img src="tg://photo?id=cover"/>' if picture else "",
        f"<h4>{html.escape(event.title)}</h4>",
        f"<p>{when}<br>{html.escape(event.location)}<br>"
        f"{html.escape(event.organizer_name)}</p>",
        f"<blockquote{folded}>{description}</blockquote>" if description else "",
    ]
    link = build_event_link(event, bot_username=bot_username)
    if link:
        parts.append(
            f'<tg-button-row><tg-button type="url" style="primary" '
            f'url="{html.escape(link, quote=True)}">'
            f"{html.escape(t('start.open_event', language))}</tg-button></tg-button-row>"
        )
    media = None
    if picture:
        cover = InputMediaPhoto(media=picture)
        media = [InputRichMessageMedia(id="cover", media=cover)]
    return InputRichMessage(html="".join(parts), media=media)


@router.callback_query(F.data.startswith(CARD_PREFIX))
async def handle_dashboard_event(
    callback: CallbackQuery, bot: Bot, session: AsyncSession
) -> None:
    language = telegram_language(callback.from_user.language_code)
    token = callback.data.removeprefix(CARD_PREFIX)
    event = await get_available_event_by_public_token(session, token)
    if event is None:
        await callback.answer(t("dashboard.event_gone", language), show_alert=True)
        return

    await record_event_action(
        session,
        event=event,
        action="open",
        source="dashboard",
        chat_id=callback.message.chat.id if callback.message else None,
    )
    await session.commit()

    username = (await bot.me()).username
    try:
        await _show_card(bot, callback, event, username, language)
    except TelegramAPIError as error:
        logger.warning("event card not shown, opening the bot: %s", error)
        await callback.answer(
            url=build_event_deep_link(
                bot_username=username, public_token=event.public_token
            )
        )
        return
    await callback.answer()


async def _show_card(
    bot: Bot, callback: CallbackQuery, event: Event, username: str, language: str
) -> None:
    async def send(with_picture: bool) -> None:
        await bot.send_rich_message(
            chat_id=callback.message.chat.id,
            rich_message=render_event_card(
                event,
                bot_username=username,
                language=language,
                with_picture=with_picture,
            ),
            ephemeral_message_parameters=EphemeralMessageParameters(
                callback_query_id=callback.id
            ),
        )

    try:
        await send(with_picture=True)
    except TelegramBadRequest as error:
        if "PHOTO_INVALID" not in str(error).upper():
            raise
        # the picture was uploaded by another bot
        await send(with_picture=False)
