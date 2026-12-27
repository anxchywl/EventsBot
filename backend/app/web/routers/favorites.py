from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import get_session
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.user import User
from app.services.catalog.analytics import record_event_action_by_ids
from app.services.catalog.events import get_event_by_public_token
from app.services.social.favorites import get_user_favorite_events
from app.services.social.friends import friend_ids, public_user_summary
from app.services.social.going import start_going, stop_going
from app.web.auth import MiniAppUser, require_current_miniapp_user, upsert_miniapp_user
from app.web.limiter import check_rate_limit
from app.web.realtime import publish_miniapp_event, schedule_analytics_changed
from app.web.routers.events import event_cache, validate_public_token
from app.web.schemas import EventListItem, FavoriteResponse
from app.web.serializers import event_list_items


router = APIRouter(tags=["miniapp-favorites"])


# counts the change and shows it on the person's other screens and to friends
async def tell_favorite_changed(
    session: AsyncSession,
    user: User,
    event: Event,
    *,
    is_favorite: bool,
    source: str,
) -> None:
    action = "favorite_add" if is_favorite else "favorite_remove"
    await record_event_action_by_ids(
        session, event_id=event.id, user_id=user.id, action=action, source=source
    )
    message = {
        "event_token": event.public_token,
        "user_id": user.id,
        "is_favorite": is_favorite,
        "target_user_ids": [*await friend_ids(session, user.id), user.id],
    }
    if is_favorite:
        message["friend"] = await public_user_summary(session, user, current_user=user)
    await session.commit()
    await publish_miniapp_event("favorite_changed", message)
    schedule_analytics_changed(action)
    event_cache.clear()


# list saved events for the current user
@router.get("/api/favorites", response_model=list[EventListItem])
async def list_favorites(
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0, le=5000),
    miniapp_user: MiniAppUser = Depends(require_current_miniapp_user),
    session: AsyncSession = Depends(get_session),
) -> list[EventListItem]:
    user = await upsert_miniapp_user(session, miniapp_user)
    today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    events = list(await get_user_favorite_events(session, user, limit, offset, today))
    return await event_list_items(session, events, user=user)


# save one event and refresh related counts
@router.post("/api/events/{public_token}/favorite", response_model=FavoriteResponse)
async def favorite_event(
    public_token: str,
    miniapp_user: MiniAppUser = Depends(require_current_miniapp_user),
    session: AsyncSession = Depends(get_session),
) -> FavoriteResponse:
    user = await upsert_miniapp_user(session, miniapp_user)
    await check_rate_limit(
        f"rate:user:{user.id}:fav",
        30,
        60,
        "Too many favorite attempts. Try again later.",
    )
    public_token = validate_public_token(public_token)
    event = await get_event_by_public_token(session, public_token)
    if not event or event.status != EventStatus.APPROVED.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event no longer available")

    changed = await start_going(session, user, event)
    await session.commit()
    if changed:
        await tell_favorite_changed(
            session, user, event, is_favorite=True, source="miniapp"
        )
    return FavoriteResponse(is_favorite=True)


# remove one saved event and refresh related counts
@router.delete("/api/events/{public_token}/favorite", response_model=FavoriteResponse)
async def unfavorite_event(
    public_token: str,
    miniapp_user: MiniAppUser = Depends(require_current_miniapp_user),
    session: AsyncSession = Depends(get_session),
) -> FavoriteResponse:
    user = await upsert_miniapp_user(session, miniapp_user)
    await check_rate_limit(
        f"rate:user:{user.id}:fav",
        30,
        60,
        "Too many favorite attempts. Try again later.",
    )
    public_token = validate_public_token(public_token)
    event = await get_event_by_public_token(session, public_token)
    if not event or event.status != EventStatus.APPROVED.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event no longer available")

    changed = await stop_going(session, user, event.id)
    await session.commit()
    if changed:
        await tell_favorite_changed(
            session, user, event, is_favorite=False, source="miniapp"
        )
    return FavoriteResponse(is_favorite=False)
