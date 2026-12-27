from __future__ import annotations

import logging
import time

from aiogram.exceptions import TelegramAPIError
from aiogram.utils.token import TokenValidationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from numer_identity import SignatureInvalid, verify_account_event
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import get_session
from app.localization import t, telegram_language
from app.services.accounts.account_deletion import (
    ACCOUNT_DELETED,
    FormerLink,
    firebase_issuer,
    handle_account_event,
    is_processed,
)
from app.web.telegram import get_web_bot

logger = logging.getLogger(__name__)

NOTICE_TIMEOUT_SECONDS = 5

# called by numer only, so it stays out of the published api description
router = APIRouter(include_in_schema=False)


def _expected_issuer(settings: Settings) -> str:
    return firebase_issuer(settings.firebase_project_id)


# the deletion is already saved, so a message that fails is only noted
async def _tell_former_link(former: FormerLink) -> None:
    text = t("unlink.account_deleted", telegram_language(former.language_code))
    try:
        await get_web_bot().send_message(
            former.telegram_id, text, request_timeout=NOTICE_TIMEOUT_SECONDS
        )
    except (TelegramAPIError, TokenValidationError, OSError) as exc:
        logger.info("deletion notice not delivered (%s)", type(exc).__name__)


@router.post("/internal/v1/account-events", status_code=status.HTTP_204_NO_CONTENT)
async def receive_account_event(
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    secret = settings.account_events_secret
    if secret is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Account events unavailable"
        )
    try:
        event = verify_account_event(
            secret=secret.get_secret_value(),
            signature_header=request.headers.get("x-numer-signature"),
            raw_body=await request.body(),
            now=time.time(),
        )
    except SignatureInvalid as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature") from exc
    if event.type == ACCOUNT_DELETED and event.issuer != _expected_issuer(settings):
        logger.warning("account deletion ignored for another issuer: %s", event.id)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Account events unavailable"
        )
    if not await is_processed(session, event.id):
        former = await handle_account_event(session, event)
        await session.commit()
        if former is not None:
            await _tell_former_link(former)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
