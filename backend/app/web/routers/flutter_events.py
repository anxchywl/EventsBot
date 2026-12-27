from __future__ import annotations

import asyncio
import json
import logging
import secrets
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import TypeAdapter
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.session import get_session
from app.localization import t, telegram_language
from app.models.enums import EventStatus, ModerationAction
from app.models.event import Event, EventCategory
from app.models.moderation import ModerationLog
from app.models.user import User
from app.services.telegram.event_sync import (
    acquire_event_lock,
    capture_event_snapshot,
    enqueue_event_sync,
)
from app.services.catalog import analytics_dashboard as analytics_service
from app.services.catalog import approved_events
from app.services.catalog.analytics import (
    NUMER_SOURCE,
    has_registered,
    is_new_open,
    record_event_action_by_ids,
)
from app.services.catalog.image_processing import run_image_work
from app.services.catalog.review import ask_moderators, moderates, review_stamp
from app.services.catalog.events import (
    CREATOR_CANCELLABLE_EVENT_STATUSES,
    DELETED_EVENT_MARKER,
    DELETABLE_EVENT_STATUSES,
    acquire_event_submission_lock,
    apply_moderation_transition,
    can_moderate_event_status,
    create_event_update_draft,
    create_pending_event,
    delete_event_completely,
    event_effective_end_time,
    event_has_ended,
    event_is_deleted,
    event_submission_fingerprint,
    event_was_moved,
    find_event_schedule_conflict,
    get_active_categories,
    get_category_by_id,
    get_event_by_client_request_id,
    get_event_by_id,
    get_pending_events,
    get_update_draft,
    get_waiting_update_draft,
    lock_event_place,
    when_and_where,
    update_event_status,
)
from app.config import get_settings
from app.services.catalog.cover_storage import (
    CoverUploadError,
    bust_cover_cache,
    consume_and_store_cover,
    delete_stored_cover_message,
    stage_cover_bytes,
    validate_cover_bytes,
)
from app.web.errors import ApiError
from app.web.flutter_auth import (
    is_admin,
    require_flutter_admin,
    require_flutter_user,
    require_flutter_write_admin,
    require_flutter_write_user,
)
from app.web.limiter import check_rate_limit
from app.web.schemas import (
    FlutterCategoryItem,
    FlutterEventCancel,
    FlutterEventCreate,
    FlutterEventItem,
    FlutterEventPatch,
    FlutterEventResubmit,
    FlutterEventStatusUpdate,
    validate_event_schedule,
    validate_event_time_range,
)
from app.web.realtime import (
    publish_miniapp_event,
    schedule_analytics_changed,
    subscribe_miniapp_events,
)
from app.web.serializers import event_cover_url
from app.web.telegram import get_web_bot

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/flutter/events", tags=["flutter-events"])


@router.get("/{event_id}/analytics")
async def owner_event_analytics(
    event_id: int,
    user: User = Depends(require_flutter_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    event = await session.get(Event, event_id)
    if event is None or event.creator_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    filters = analytics_service.AnalyticsFilters(event_id=event_id)
    engagement = await analytics_service.compute_engagement(session, filters, 30)
    ratings = await analytics_service.compute_ratings(session, filters, 1)
    moderation = await analytics_service.compute_event_moderation_detail(
        session, event_id
    )
    return {
        "event_id": event_id,
        "engagement": engagement["totals"],
        "views_over_time": engagement["views_over_time"],
        "moderation": moderation,
        "average_rating": ratings["average"],
        "total_reviews": ratings["total_reviews"],
        "rating_distribution": ratings["distribution"],
    }


_FLUTTER_SSE_MAX_CONNECTION_SECONDS = 300
# spread forced reconnects so a fleet that connected together (e.g. right after a
# deploy) does not all reconnect on the same second — a thundering herd
_FLUTTER_SSE_DISCONNECT_JITTER_SECONDS = 60


async def _event_update_targets(
    session: AsyncSession,
    creator_user_id: int,
) -> list[int]:
    admin_ids = (await session.scalars(select(User.id).where(moderates()))).all()
    return sorted({creator_user_id, *admin_ids})


async def _publish_event_status_change(
    session: AsyncSession,
    event: Event,
    previous_status: str,
) -> None:
    payload: dict[str, object] = {
        "event_id": event.id,
        "public_token": event.public_token,
        "status": event.status,
    }
    if (
        previous_status != EventStatus.APPROVED.value
        and event.status != EventStatus.APPROVED.value
    ):
        payload["target_user_ids"] = await _event_update_targets(
            session,
            event.creator_user_id,
        )
    await publish_miniapp_event("event_status_changed", payload)


async def _publish_event_deleted(session: AsyncSession, event: Event) -> None:
    await publish_miniapp_event(
        "event_deleted",
        {
            "event_id": event.id,
            "public_token": event.public_token,
            "target_user_ids": await _event_update_targets(
                session,
                event.creator_user_id,
            ),
        },
    )


# Flutter and the Mini App share the one canonical cover-versioning helper so
# both emit identical `?v=<poster_file_id>` URLs. The version is what makes the
# media endpoint's `immutable` cache headers safe: replacing a cover changes the
# file id (and therefore the URL), so a client's cached image is invalidated the
# instant the cover changes; removing a cover yields null.
def _cover_url(event: Event) -> str | None:
    return event_cover_url(event)


# notes and needs are between the creator and the coordinators, a reader gets no such fields
def _serialize_event(event: Event, viewer: User | None = None) -> FlutterEventItem:
    item = FlutterEventItem(
        id=event.id,
        public_token=event.public_token,
        title=event.title,
        description=event.description,
        event_date=event.event_date.isoformat(),
        event_time=event.event_time.strftime("%H:%M"),
        event_end_time=event.event_end_time.strftime("%H:%M")
        if event.event_end_time
        else None,
        location=event.location,
        category=event.category.name,
        organizer_name=event.organizer_name,
        status=event.status,
        cover_url=_cover_url(event),
        registration_url=event.registration_url,
        submitted_at=event.created_at.isoformat() if event.created_at else "",
        parent_event_id=event.parent_event_id,
    )
    if viewer is not None and (event.creator_user_id == viewer.id or is_admin(viewer)):
        item.it_equipment = event.it_equipment
        item.materials = event.materials
        item.moderation_note = event.moderation_note
        item.version = review_stamp(event)
    return item


_event_list = TypeAdapter(list[FlutterEventItem])


# sole trust boundary for flutter cover uploads
@router.post("/cover")
async def upload_cover(
    file: UploadFile = File(...),
    user: User = Depends(require_flutter_write_user),
) -> dict:
    await check_rate_limit(
        f"rate:flutter:{user.id}:cover_upload",
        30,
        3600,
        "Too many cover uploads. Please try again later.",
    )

    settings = get_settings()
    if settings.media_storage_chat_id is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "cover_failed",
            "Cover uploads are not configured.",
        )

    # read past the limit to reject oversized uploads
    raw = await file.read(settings.media_max_upload_bytes + 1)

    try:
        # pillow work belongs off the event loop
        clean = await run_image_work(
            validate_cover_bytes, raw, file.filename, file.content_type
        )
    except CoverUploadError as exc:
        raise ApiError(exc.status_code, exc.code, exc.detail) from exc

    # store in telegram only after event submission
    token = await stage_cover_bytes(clean, user.id)
    return {"cover_ref": token}


def _place_taken() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "place_taken",
        "This location is already booked during that time",
    )


# redeem a staging token without trusting client file ids. When a mutable
# `sent_messages` list is supplied, the storage-channel message id of a freshly
# sent cover is appended to it so the caller can delete the image if the
# surrounding DB transaction fails to commit. Returns both the reusable file id
# and the storage-channel message id so the caller can persist the latter and
# delete the image once the event is retired.
async def _redeem_cover_ref(
    cover_ref: str, user_id: int, sent_messages: list[int]
) -> tuple[str, int | None]:
    try:
        file_id = await consume_and_store_cover(
            cover_ref, user_id, sent_messages=sent_messages
        )
    except CoverUploadError as exc:
        raise ApiError(exc.status_code, exc.code, exc.detail) from exc
    if file_id is None:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "cover_expired",
            "Cover reference is invalid or expired.",
        )
    storage_message_id = sent_messages[-1] if sent_messages else None
    return file_id, storage_message_id


async def _apply_cover_change(
    event: Event,
    *,
    cover_ref: str | None,
    remove_cover: bool,
    user_id: int,
    sent_messages: list[int],
    orphaned_messages: list[int],
) -> None:
    # a cover that leaves this row (replaced or removed) can no longer be
    # reached, so its storage image is queued for deletion after commit
    def _retire_current_cover() -> None:
        if event.poster_storage_message_id:
            orphaned_messages.append(event.poster_storage_message_id)
        event.poster_storage_message_id = None

    if remove_cover:
        if event.poster_file_id:
            await bust_cover_cache(event.poster_file_id)
        _retire_current_cover()
        event.poster_file_id = None
        return
    if not cover_ref:
        return
    file_id, storage_message_id = await _redeem_cover_ref(
        cover_ref, user_id, sent_messages
    )
    if event.poster_file_id and event.poster_file_id != file_id:
        await bust_cover_cache(event.poster_file_id)
        _retire_current_cover()
    event.poster_file_id = file_id
    event.poster_storage_message_id = storage_message_id


# commit the transaction, deleting any freshly-uploaded cover images from the
# storage channel if the commit fails — otherwise the images are sent to
# Telegram but never referenced by a persisted row (orphans).
async def _commit_with_cover_cleanup(
    session: AsyncSession, sent_messages: list[int]
) -> None:
    try:
        await session.commit()
    except Exception:
        for message_id in sent_messages:
            await delete_stored_cover_message(message_id)
        raise


# delete cover images the committed change orphaned (a replaced or removed
# cover). best-effort: a failure only leaves an unreferenced image behind.
async def _delete_orphaned_covers(orphaned_messages: list[int]) -> None:
    for message_id in orphaned_messages:
        await delete_stored_cover_message(message_id)


@router.get("/categories", response_model=list[FlutterCategoryItem])
async def list_categories(
    user: User = Depends(require_flutter_user),
    session: AsyncSession = Depends(get_session),
) -> list[FlutterCategoryItem]:
    categories = await get_active_categories(session)
    return [FlutterCategoryItem(id=c.id, name=c.name, slug=c.slug) for c in categories]


@router.get("", response_model=list[FlutterEventItem])
async def list_events(
    search: str | None = Query(default=None, max_length=100),
    category_slug: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=200, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10_000),
    # without one, as an older app asks, all of them
    period: Literal["upcoming", "past"] | None = None,
    user: User = Depends(require_flutter_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    days = _days_of(period)
    if search:
        return _json_page(
            await _approved_page(session, search, category_slug, limit, offset, days)
        )
    # the page is the same for every student, so one request builds it for all
    key = (category_slug, limit, offset, days)
    version = await approved_events.approved_events_version(session)
    page = approved_events.cached_page(version, key)
    if page is None:
        await session.commit()
        async with approved_events.building:
            page = approved_events.cached_page(version, key)
            if page is None:
                page = await _approved_page(
                    session, None, category_slug, limit, offset, days
                )
                approved_events.keep_page(version, key, page)
    return _json_page(page)


# the last night can still be going on, so yesterday is in both
def _days_of(period: str | None) -> tuple[str, date] | None:
    if period is None:
        return None
    today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    return period, today - timedelta(days=1) if period == "upcoming" else today


def _json_page(page: bytes) -> Response:
    return Response(page, media_type="application/json")


async def _approved_page(
    session: AsyncSession,
    search: str | None,
    category_slug: str | None,
    limit: int,
    offset: int,
    days: tuple[str, date] | None = None,
) -> bytes:
    stmt = (
        select(Event)
        .join(Event.category)
        .where(Event.status == EventStatus.APPROVED.value)
        .options(selectinload(Event.category))
    )
    if days is not None and days[0] == "past":
        # the latest first, so a page further down is further back
        stmt = stmt.where(Event.event_date <= days[1]).order_by(
            Event.event_date.desc(), Event.event_time.desc(), Event.id.desc()
        )
    else:
        if days is not None:
            stmt = stmt.where(Event.event_date >= days[1])
        stmt = stmt.order_by(
            Event.event_date.asc(), Event.event_time.asc(), Event.id.asc()
        )

    if search:
        # escape LIKE metacharacters so a search of "%%" or "____" is treated as
        # literal text, not a wildcard that scans every row at maximum cost
        escaped = (
            search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        term = f"%{escaped}%"
        stmt = stmt.where(
            func.lower(Event.title).like(func.lower(term), escape="\\")
            | func.lower(Event.description).like(func.lower(term), escape="\\")
        )
    if category_slug:
        stmt = stmt.where(EventCategory.slug == category_slug)
    stmt = stmt.offset(offset).limit(limit)

    result = await session.execute(stmt)
    return _event_list.dump_json(
        [_serialize_event(event) for event in result.scalars()], exclude_unset=True
    )


@router.get("/my", response_model=list[FlutterEventItem])
async def list_my_events(
    limit: int = Query(default=200, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10_000),
    user: User = Depends(require_flutter_user),
    session: AsyncSession = Depends(get_session),
) -> list[FlutterEventItem]:
    result = await session.execute(
        select(Event)
        .where(
            Event.creator_user_id == user.id,
            or_(
                Event.moderation_note.is_(None),
                Event.moderation_note != DELETED_EVENT_MARKER,
            ),
        )
        .options(selectinload(Event.category))
        .order_by(Event.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    return [_serialize_event(event, user) for event in result.scalars().all()]


@router.get("/pending", response_model=list[FlutterEventItem])
async def list_pending_events(
    include_rejected: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10_000),
    user: User = Depends(require_flutter_admin),
    session: AsyncSession = Depends(get_session),
) -> list[FlutterEventItem]:
    events = await get_pending_events(session, include_rejected=include_rejected)
    return [_serialize_event(event, user) for event in events[offset : offset + limit]]


@router.get("/updates")
async def flutter_event_updates(
    user: User = Depends(require_flutter_user),
) -> StreamingResponse:
    async def stream():
        yield ": connected\n\n"
        iterator = subscribe_miniapp_events(user.id)
        loop = asyncio.get_running_loop()
        disconnect_at = (
            loop.time()
            + _FLUTTER_SSE_MAX_CONNECTION_SECONDS
            + secrets.randbelow(_FLUTTER_SSE_DISCONNECT_JITTER_SECONDS * 1000) / 1000
        )
        try:
            while loop.time() < disconnect_at:
                try:
                    timeout = min(15.0, disconnect_at - loop.time())
                    message = await asyncio.wait_for(anext(iterator), timeout=timeout)
                    yield f"event: {message['type']}\n"
                    yield f"data: {json.dumps(message)}\n\n"
                except asyncio.TimeoutError:
                    if loop.time() < disconnect_at:
                        yield ": ping\n\n"
                except StopAsyncIteration:
                    break
        finally:
            await iterator.aclose()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/{event_id}", response_model=FlutterEventItem, response_model_exclude_unset=True
)
async def get_event(
    event_id: int,
    user: User = Depends(require_flutter_user),
    session: AsyncSession = Depends(get_session),
) -> FlutterEventItem:
    event = await get_event_by_id(session, event_id)
    if event is None or event_is_deleted(event):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    user_is_admin = is_admin(user)
    is_approved = event.status == EventStatus.APPROVED.value
    is_owner = event.creator_user_id == user.id
    if not user_is_admin and not is_approved and not is_owner:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    return _serialize_event(event, user)


# opens are counted once in a while per person, the lists refresh events on their own
@router.post("/{event_id}/opened", status_code=status.HTTP_204_NO_CONTENT)
async def count_open(
    event_id: int,
    user: User = Depends(require_flutter_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    if await _is_public(session, event_id) and await is_new_open(
        event_id, f"user:{user.id}", NUMER_SOURCE
    ):
        await _count(session, event_id, user, "open")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{event_id}/register", status_code=status.HTTP_204_NO_CONTENT)
async def count_registration(
    event_id: int,
    user: User = Depends(require_flutter_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    if await _is_public(session, event_id) and not await has_registered(
        session, event_id, user
    ):
        await _count(session, event_id, user, "register_click")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _is_public(session: AsyncSession, event_id: int) -> bool:
    event = await session.get(Event, event_id)
    return event is not None and event.status == EventStatus.APPROVED.value


async def _count(session: AsyncSession, event_id: int, user: User, action: str) -> None:
    await record_event_action_by_ids(
        session,
        event_id=event_id,
        user_id=user.id,
        action=action,
        source=NUMER_SOURCE,
    )
    await session.commit()
    schedule_analytics_changed(action)


@router.post("", response_model=FlutterEventItem, status_code=201)
async def submit_event(
    payload: FlutterEventCreate,
    user: User = Depends(require_flutter_write_user),
    session: AsyncSession = Depends(get_session),
) -> FlutterEventItem:
    request_fingerprint: str | None = None
    if payload.client_request_id is not None:
        request_fingerprint = event_submission_fingerprint(
            payload.model_dump(
                mode="json",
                exclude={"client_request_id"},
            )
        )
        await acquire_event_submission_lock(
            session,
            f"event-request:{payload.client_request_id}",
        )
        existing = await get_event_by_client_request_id(
            session,
            payload.client_request_id,
        )
        if existing is not None:
            if (
                existing.creator_user_id != user.id
                or existing.client_request_fingerprint != request_fingerprint
            ):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "request_conflict",
                    "This event request could not be completed",
                )
            return _serialize_event(existing, user)

    settings = get_settings()
    await check_rate_limit(
        f"rate:flutter:{user.id}:event_submit",
        settings.flutter_event_submit_rate_limit,
        settings.flutter_event_submit_rate_window_seconds,
        "Too many event submissions. Please try again later.",
    )

    category = await get_category_by_id(session, payload.category_id)
    if category is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "category_missing", "Category not found"
        )

    event_time, event_end_time = validate_event_schedule(
        payload.event_date,
        payload.event_time,
        payload.event_end_time,
    )
    await lock_event_place(session, payload.location)
    conflict = await find_event_schedule_conflict(
        session,
        event_date=payload.event_date,
        event_time=event_time,
        event_end_time=event_end_time,
        location=payload.location,
    )
    if conflict is not None:
        raise _place_taken()

    # fail forged tokens before creating the event
    sent_covers: list[int] = []
    poster_file_id: str | None = None
    poster_storage_message_id: int | None = None
    if payload.cover_ref:
        poster_file_id, poster_storage_message_id = await _redeem_cover_ref(
            payload.cover_ref, user.id, sent_covers
        )

    event = await create_pending_event(
        session,
        creator=user,
        event_data={
            "title": payload.title,
            "client_request_id": payload.client_request_id,
            "client_request_fingerprint": request_fingerprint,
            "description": payload.description,
            "event_date": payload.event_date,
            "event_time": event_time,
            "event_end_time": event_end_time,
            "location": payload.location,
            "category_id": payload.category_id,
            "organizer": payload.organizer_name,
            "it_equipment": payload.it_equipment,
            "materials": payload.materials,
            "registration_url": payload.registration_url,
            "poster_file_id": poster_file_id,
            "poster_storage_message_id": poster_storage_message_id,
        },
    )
    await ask_moderators(session, event)
    await _commit_with_cover_cleanup(session, sent_covers)

    created = await get_event_by_id(session, event.id)
    return _serialize_event(created, user)


_EDITED_FIELDS = (
    "title",
    "description",
    "event_date",
    "event_time",
    "event_end_time",
    "location",
    "category_id",
    "organizer_name",
    "it_equipment",
    "materials",
    "registration_url",
)


# the shape the form sends, clients differ in the spaces around what is typed
def _form_value(value: object) -> object:
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, str):
        lines = [" ".join(line.split()) for line in value.strip().splitlines()]
        return "\n".join(lines) or None
    return value


# a field the form left as it was shown keeps what the waiting draft has
def _keep_waiting_fields(
    payload: FlutterEventResubmit, shown: Event, waiting: Event
) -> FlutterEventResubmit:
    kept = {}
    for name in _EDITED_FIELDS:
        sent = _form_value(getattr(payload, name))
        is_untouched = shown.id != waiting.id and sent == _form_value(
            getattr(shown, name)
        )
        if name not in payload.model_fields_set or is_untouched:
            value = getattr(waiting, name)
            kept[name] = _form_value(value) if isinstance(value, time) else value
    return payload.model_copy(update=kept)


# creator submits corrections or a moderated update to a published event
@router.post("/{event_id}/resubmit", response_model=FlutterEventItem)
async def resubmit_event(
    event_id: int,
    payload: FlutterEventResubmit,
    user: User = Depends(require_flutter_write_user),
    session: AsyncSession = Depends(get_session),
) -> FlutterEventItem:
    event = await get_event_by_id(session, event_id)
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    if event.creator_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    # serialize all edits to the same event before checking its current state
    await acquire_event_submission_lock(session, f"event-edit:{event.id}")
    event = await get_event_by_id(session, event_id)
    if event is None or event.creator_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    if event_is_deleted(event) or event.status not in (
        EventStatus.PENDING.value,
        EventStatus.NEEDS_CHANGES.value,
        EventStatus.RESUBMITTED.value,
        EventStatus.APPROVED.value,
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "wrong_state",
            "This event cannot be resubmitted in its current state.",
        )

    is_published_edit = event.status == EventStatus.APPROVED.value

    request_fingerprint: str | None = None
    if payload.client_request_id is not None:
        request_fingerprint = event_submission_fingerprint(
            {
                "parent_event_id": event.id,
                **payload.model_dump(
                    mode="json",
                    # a retry of an older app has to match what it sent before
                    exclude={"client_request_id"}
                    if payload.base_event_id
                    else {"client_request_id", "base_event_id"},
                ),
            }
        )
        await acquire_event_submission_lock(
            session,
            f"event-request:{payload.client_request_id}",
        )
        existing = await get_event_by_client_request_id(
            session,
            payload.client_request_id,
        )
        if existing is not None:
            if (
                existing.creator_user_id != user.id
                or (existing.id != event.id and existing.parent_event_id != event.id)
                or existing.client_request_fingerprint != request_fingerprint
            ):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "request_conflict",
                    "This event request could not be completed",
                )
            return _serialize_event(existing, user)

    settings = get_settings()
    await check_rate_limit(
        f"rate:flutter:{user.id}:event_submit",
        settings.flutter_event_submit_rate_limit,
        settings.flutter_event_submit_rate_window_seconds,
        "Too many event submissions. Please try again later.",
    )

    shown = event
    waiting: Event | None = None
    if is_published_edit:
        shown = (
            await get_update_draft(session, event.id, payload.base_event_id) or event
        )
        waiting = await get_waiting_update_draft(session, event.id)
        if waiting is None and shown.status == EventStatus.NEEDS_CHANGES.value:
            waiting = shown
        if waiting is not None:
            payload = _keep_waiting_fields(payload, shown, waiting)

    event_date = payload.event_date or event.event_date
    event_time_value = payload.event_time or event.event_time.strftime("%H:%M")
    event_end_time_value = payload.event_end_time or (
        event.event_end_time.strftime("%H:%M") if event.event_end_time else None
    )
    if event_end_time_value is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Event end time is required",
        )
    try:
        event_time, event_end_time = validate_event_schedule(
            event_date,
            event_time_value,
            event_end_time_value,
        )
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            str(exc),
        ) from exc

    location = payload.location or event.location
    await lock_event_place(session, location)
    conflict = await find_event_schedule_conflict(
        session,
        event_date=event_date,
        event_time=event_time,
        event_end_time=event_end_time,
        location=location,
        exclude_event_ids={
            related_id
            for related_id in (
                event.id,
                event.parent_event_id,
                waiting.id if waiting else None,
            )
            if related_id is not None
        },
    )
    if conflict is not None:
        raise _place_taken()

    category_id = payload.category_id or event.category_id
    if payload.category_id is not None:
        category = await get_category_by_id(session, category_id)
        if category is None:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "category_missing", "Category not found"
            )

    sent_covers: list[int] = []
    orphaned_covers: list[int] = []
    if is_published_edit:
        # the draft owns any freshly uploaded cover; when it reuses or drops the
        # parent's cover it carries no storage message, so the parent's image is
        # only retired if the draft is approved (see apply_moderation_transition)
        cover_source = waiting or (event if event_is_deleted(shown) else shown)
        poster_file_id = cover_source.poster_file_id
        poster_storage_message_id = None
        if payload.remove_cover:
            poster_file_id = None
        elif payload.cover_ref:
            poster_file_id, poster_storage_message_id = await _redeem_cover_ref(
                payload.cover_ref,
                user.id,
                sent_covers,
            )
        elif cover_source is not event:
            # the image moves on, retiring its draft would delete it
            poster_storage_message_id = cover_source.poster_storage_message_id
            cover_source.poster_storage_message_id = None

        draft = await create_event_update_draft(
            session,
            parent=event,
            creator=user,
            event_data={
                "title": payload.title or event.title,
                "client_request_id": payload.client_request_id,
                "client_request_fingerprint": request_fingerprint,
                "description": payload.description or event.description,
                "event_date": event_date,
                "event_time": event_time,
                "event_end_time": event_end_time,
                "location": location,
                "category_id": category_id,
                "organizer": payload.organizer_name or event.organizer_name,
                "it_equipment": payload.it_equipment
                if "it_equipment" in payload.model_fields_set
                else event.it_equipment,
                "materials": payload.materials
                if "materials" in payload.model_fields_set
                else event.materials,
                "registration_url": payload.registration_url
                if "registration_url" in payload.model_fields_set
                else event.registration_url,
                "poster_file_id": poster_file_id,
                "poster_storage_message_id": poster_storage_message_id,
            },
            replaces=waiting,
            orphaned_covers=orphaned_covers,
        )
        await ask_moderators(session, draft)
        await _commit_with_cover_cleanup(session, sent_covers)
        await _delete_orphaned_covers(orphaned_covers)
        created = await get_event_by_id(session, draft.id)
        return _serialize_event(created, user)

    # unpublished corrections remain on the same request row
    if payload.client_request_id is not None:
        event.client_request_id = payload.client_request_id
        event.client_request_fingerprint = request_fingerprint
    if payload.category_id is not None:
        event.category_id = payload.category_id
    if payload.title is not None:
        event.title = payload.title
    if payload.description is not None:
        event.description = payload.description
    if payload.event_date is not None:
        event.event_date = event_date
    if payload.event_time is not None:
        event.event_time = event_time
    if payload.event_end_time is not None:
        event.event_end_time = event_end_time
    if payload.location is not None:
        event.location = payload.location
    if payload.organizer_name is not None:
        event.organizer_name = payload.organizer_name
    if "it_equipment" in payload.model_fields_set:
        event.it_equipment = payload.it_equipment
    if "materials" in payload.model_fields_set:
        event.materials = payload.materials
    if "registration_url" in payload.model_fields_set:
        event.registration_url = payload.registration_url

    await _apply_cover_change(
        event,
        cover_ref=payload.cover_ref,
        remove_cover=payload.remove_cover,
        user_id=user.id,
        sent_messages=sent_covers,
        orphaned_messages=orphaned_covers,
    )

    # one nobody has answered yet stays a new request
    if event.status != EventStatus.PENDING.value:
        event.status = EventStatus.RESUBMITTED.value

    session.add(
        ModerationLog(
            event_id=event.id,
            actor_user_id=user.id,
            action=ModerationAction.RESUBMITTED.value,
            comment=payload.note,
        )
    )
    await session.flush()
    await ask_moderators(session, event)

    await _commit_with_cover_cleanup(session, sent_covers)
    await _delete_orphaned_covers(orphaned_covers)

    updated = await get_event_by_id(session, event_id)
    return _serialize_event(updated, user)


@router.patch("/{event_id}", response_model=FlutterEventItem)
async def patch_event(
    event_id: int,
    payload: FlutterEventPatch,
    user: User = Depends(require_flutter_write_admin),
    session: AsyncSession = Depends(get_session),
) -> FlutterEventItem:
    await acquire_event_lock(session, event_id)
    event = await get_event_by_id(session, event_id)
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    if payload.event_time is not None or payload.event_end_time is not None:
        event_time_value = payload.event_time or event.event_time.strftime("%H:%M")
        event_end_time_value = payload.event_end_time or (
            event.event_end_time.strftime("%H:%M") if event.event_end_time else None
        )
        if event_end_time_value is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Event end time is required",
            )
        try:
            event_time, event_end_time = validate_event_time_range(
                event_time_value,
                event_end_time_value,
            )
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                str(exc),
            ) from exc

        await lock_event_place(session, event.location)
        conflict = await find_event_schedule_conflict(
            session,
            event_date=event.event_date,
            event_time=event_time,
            event_end_time=event_end_time,
            location=event.location,
            exclude_event_id=event.id,
        )
        if conflict is not None:
            raise _place_taken()

        old_place = when_and_where(event)
        event.event_time = event_time
        event.event_end_time = event_end_time
        await session.flush()
        if event.status == EventStatus.APPROVED.value:
            await event_was_moved(session, event, old_place)

    sent_covers: list[int] = []
    orphaned_covers: list[int] = []
    await _apply_cover_change(
        event,
        cover_ref=payload.cover_ref,
        remove_cover=payload.remove_cover,
        user_id=user.id,
        sent_messages=sent_covers,
        orphaned_messages=orphaned_covers,
    )
    if event.status == EventStatus.APPROVED.value:
        await session.flush()
        await enqueue_event_sync(
            session,
            event_id=event_id,
            operation="edited",
            snapshot=await capture_event_snapshot(session, event_id),
        )

    await _commit_with_cover_cleanup(session, sent_covers)
    await _delete_orphaned_covers(orphaned_covers)
    updated = await get_event_by_id(session, event_id)
    return _serialize_event(updated, user)


@router.post("/{event_id}/cancel", response_model=FlutterEventItem)
async def cancel_event(
    event_id: int,
    payload: FlutterEventCancel,
    user: User = Depends(require_flutter_write_user),
    session: AsyncSession = Depends(get_session),
) -> FlutterEventItem:
    existing = await get_event_by_id(session, event_id)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    if existing.creator_user_id != user.id and not is_admin(user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    await acquire_event_lock(session, event_id)
    current = await get_event_by_id(session, event_id)
    if current is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    if current.creator_user_id != user.id and not is_admin(user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    if current.status == EventStatus.CANCELLED.value:
        return _serialize_event(current, user)
    if current.status not in CREATOR_CANCELLABLE_EVENT_STATUSES:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "wrong_state",
            "This event cannot be cancelled in its current state.",
        )

    previous_status = current.status
    snapshot = await capture_event_snapshot(session, event_id)
    event = await update_event_status(
        session,
        event_id,
        EventStatus.CANCELLED,
        user,
        payload.comment,
    )
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    await enqueue_event_sync(
        session,
        event_id=event_id,
        operation=EventStatus.CANCELLED.value,
        snapshot=snapshot,
    )
    await session.commit()

    await _publish_event_status_change(session, event, previous_status)
    await _notify_creator(event)
    return _serialize_event(event, user)


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: int,
    user: User = Depends(require_flutter_write_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    existing = await get_event_by_id(session, event_id)
    if existing is None or event_is_deleted(existing):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if existing.creator_user_id != user.id and not is_admin(user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    if existing.status not in DELETABLE_EVENT_STATUSES:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "wrong_state",
            "Cancel the event before deleting it.",
        )

    deleted = await delete_event_completely(
        session,
        bot=None,
        event_id=event_id,
        allowed_statuses=DELETABLE_EVENT_STATUSES,
    )
    if not deleted:
        current = await session.get(Event, event_id)
        if current is not None:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "wrong_state",
                "This event cannot be deleted in its current state.",
            )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    await session.commit()
    await _publish_event_deleted(session, existing)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{event_id}/status", response_model=FlutterEventItem)
async def moderate_event(
    event_id: int,
    payload: FlutterEventStatusUpdate,
    user: User = Depends(require_flutter_write_admin),
    session: AsyncSession = Depends(get_session),
) -> FlutterEventItem:
    existing = await get_event_by_id(session, event_id)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

    new_status = EventStatus(payload.status)
    lock_event_id = existing.parent_event_id or existing.id

    if not await _acquire_moderation_lock(lock_event_id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "being_decided",
            "Another moderator is updating this event. Please try again.",
        )

    try:
        await acquire_event_lock(session, lock_event_id)
        current = await get_event_by_id(session, event_id)
        if current is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")

        # another decision may have ended while this one waited for the lock
        await session.refresh(current)
        previous_status = current.status
        if payload.seen_version not in (None, review_stamp(current)):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "changed_meanwhile",
                "This event has changed since you opened it.",
            )
        if not can_moderate_event_status(previous_status, new_status):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "wrong_state",
                "This event cannot move to that status.",
            )

        if new_status == EventStatus.APPROVED:
            if event_has_ended(current):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "event_over",
                    "Past events cannot be approved.",
                )
            await lock_event_place(session, current.location)
            excluded_ids = {current.id}
            if current.parent_event_id is not None:
                excluded_ids.add(current.parent_event_id)
            conflict = await find_event_schedule_conflict(
                session,
                event_date=current.event_date,
                event_time=current.event_time,
                event_end_time=event_effective_end_time(current),
                location=current.location,
                exclude_event_ids=excluded_ids,
            )
            if conflict is not None:
                raise _place_taken()

        sync_event_id = (
            current.parent_event_id
            if new_status == EventStatus.APPROVED
            and current.parent_event_id is not None
            else current.id
        )
        snapshot = await capture_event_snapshot(session, sync_event_id)
        orphaned_covers: list[int] = []
        try:
            event = await apply_moderation_transition(
                session,
                current,
                new_status,
                user,
                payload.comment,
                orphaned_covers=orphaned_covers,
            )
        except ValueError as exc:
            raise ApiError(status.HTTP_409_CONFLICT, "wrong_state", str(exc)) from exc

        await enqueue_event_sync(
            session,
            event_id=event.id,
            operation=new_status.value,
            snapshot=snapshot,
        )
        await session.commit()
    finally:
        await _release_moderation_lock(lock_event_id)

    await _delete_orphaned_covers(orphaned_covers)

    if event.id != event_id:
        await _publish_event_deleted(session, existing)
    await _publish_event_status_change(session, event, previous_status)
    await _notify_creator(event)
    return _serialize_event(event, user)


# Redis SET NX idempotency lock mirroring _should_record_open in
# web/routers/events.py. Fails open when Redis is unavailable so a cache outage
# never hard-breaks moderation; the DB advisory lock still serializes the write.
async def _acquire_moderation_lock(event_id: int) -> bool:
    from app.db.redis import get_redis

    try:
        return bool(
            await get_redis().set(f"moderation:lock:{event_id}", "1", ex=30, nx=True)
        )
    except Exception:
        return True


async def _release_moderation_lock(event_id: int) -> None:
    from app.db.redis import get_redis

    try:
        await get_redis().delete(f"moderation:lock:{event_id}")
    except Exception:
        pass


_TOLD_STATUSES = {"approved", "rejected", "needs_changes", "cancelled"}


# best-effort telegram notification, never blocking the http response
async def _notify_creator(event: Event) -> None:
    creator = event.creator
    if creator is None or creator.telegram_id <= 0:
        return
    try:
        import html

        language = telegram_language(creator.language_code)
        title = html.escape(event.title)
        message = _creator_status_message(title, event.status, language)
        # include the coordinator's comment so the submitter sees it on any
        # decision (approved / rejected / needs_changes)
        note = (event.moderation_note or "").strip()
        if note:
            message += (
                f"\n\n<b>{t('decision.comment', language)}:</b> {html.escape(note)}"
            )
        await get_web_bot().send_message(
            creator.telegram_id,
            message,
            parse_mode="HTML",
        )
    except Exception:
        logger.warning("failed to notify creator for event %s", event.id)


def _creator_status_message(title: str, event_status: str, language: str) -> str:
    key = event_status if event_status in _TOLD_STATUSES else "updated"
    return t(f"decision.{key}", language, title=title)
