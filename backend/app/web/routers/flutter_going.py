from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.user import User
from app.services.social.going import (
    FROM_NUMER,
    FROM_TELEGRAM,
    choose_reminders,
    going_events,
    going_ids,
    start_going,
    stop_going,
)
from app.web.flutter_auth import require_flutter_write_user
from app.web.limiter import check_rate_limit
from app.web.routers.favorites import tell_favorite_changed
from app.web.routers.flutter_events import _serialize_event
from app.web.schemas import FlutterGoing, FlutterGoingChange

router = APIRouter(prefix="/api/flutter/going", tags=["flutter-going"])


# takes what the phone changed since it last asked and answers with the whole list
@router.post("", response_model=FlutterGoing, response_model_exclude_unset=True)
async def sync_going(
    payload: FlutterGoingChange,
    user: User = Depends(require_flutter_write_user),
    session: AsyncSession = Depends(get_session),
) -> FlutterGoing:
    await check_rate_limit(
        f"rate:user:{user.id}:going", 60, 60, "Too many requests. Try again later."
    )
    is_linked = user.telegram_id > 0
    if payload.reminders_from == FROM_TELEGRAM and not is_linked:
        raise HTTPException(status.HTTP_409_CONFLICT, "Telegram is not linked")
    if payload.reminders_from is not None:
        await choose_reminders(session, user, payload.reminders_from)

    changed: list[tuple[Event, bool]] = []
    ids = set(payload.add) | set(payload.remove)
    events = await session.scalars(select(Event).where(Event.id.in_(ids)))
    for event in sorted(events, key=lambda event: event.id):
        if event.id in payload.remove:
            if await stop_going(session, user, event.id):
                changed.append((event, False))
        elif event.status == EventStatus.APPROVED.value:
            if await start_going(session, user, event):
                changed.append((event, True))
    result = FlutterGoing(
        user_id=user.id,
        event_ids=await going_ids(session, user),
        events=[_serialize_event(event) for event in await going_events(session, user)],
        reminders_from=user.reminders_from if is_linked else FROM_NUMER,
        telegram_linked=is_linked,
    )
    await session.commit()
    for event, is_going in changed:
        await tell_favorite_changed(
            session, user, event, is_favorite=is_going, source="numer"
        )
    return result
