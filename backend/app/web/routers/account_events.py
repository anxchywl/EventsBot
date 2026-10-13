from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from numer_identity import SignatureInvalid, verify_account_event
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import get_session
from app.services.account_deletion import (
    ACCOUNT_DELETED,
    handle_account_event,
    is_processed,
)

FIREBASE_ISSUER_PREFIX = "https://securetoken.google.com/"

logger = logging.getLogger(__name__)

# called by numer only, so it stays out of the published api description
router = APIRouter(include_in_schema=False)


def _expected_issuer(settings: Settings) -> str:
    project_id = (settings.firebase_project_id or "").strip()
    # an empty value matches no issuer, since verified events never carry one
    return f"{FIREBASE_ISSUER_PREFIX}{project_id}" if project_id else ""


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
        await handle_account_event(session, event)
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
