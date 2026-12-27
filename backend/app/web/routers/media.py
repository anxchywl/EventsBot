from __future__ import annotations

import asyncio
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.redis import get_media_redis
from app.db.session import get_session
from app.services.catalog.events import get_event_by_public_token
from app.services.catalog.image_processing import process_image_queued
from app.web.auth import MiniAppUser, get_real_ip, require_current_miniapp_user
from app.web.limiter import check_rate_limit
from app.web.routers.events import validate_public_token
from app.web.telegram import get_web_bot


router = APIRouter(prefix="/api/events", tags=["miniapp-media"])

# a whole campus can share one address, only a cover that is not cached costs much
_COVERS_PER_MINUTE = 6000
_NEW_COVERS_PER_MINUTE = 120

_preparing: dict[str, asyncio.Task[bytes]] = {}


class _LimitedBytesIO(BytesIO):
    def __init__(self, max_size_bytes: int) -> None:
        super().__init__()
        self._max_size_bytes = max_size_bytes

    def write(self, data: bytes) -> int:
        if self.tell() + len(data) > self._max_size_bytes:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File is too large to cache"
            )
        return super().write(data)


@router.get("/{public_token}/cover")
async def event_cover(
    public_token: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    await check_rate_limit(
        f"rate:ip:{get_real_ip(request)}:cover_media",
        _COVERS_PER_MINUTE,
        60,
        "Too many media requests. Try again later.",
    )
    public_token = validate_public_token(public_token)
    event = await get_event_by_public_token(session, public_token)
    if not event or not event.poster_file_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Cover not found")

    settings = get_settings()
    file_id = event.poster_file_id
    redis_key = f"media:cover:{file_id}:cover"
    # telegram can take seconds, others need the connection meanwhile
    await session.close()

    try:
        cover = await get_media_redis().get(redis_key)
    except Exception:
        cover = None
    if cover is None:
        await check_rate_limit(
            f"rate:ip:{get_real_ip(request)}:cover_new",
            _NEW_COVERS_PER_MINUTE,
            60,
            "Too many media requests. Try again later.",
        )
        cover = await _prepare_once(file_id, redis_key)

    return _media_response(
        cover, max_age=settings.media_cover_cache_ttl, immutable=True, public=True
    )


# everybody who opens a new cover at the same time waits for one download
async def _prepare_once(file_id: str, redis_key: str) -> bytes:
    task = _preparing.get(redis_key)
    if task is None:
        task = asyncio.create_task(_prepare_cover(file_id, redis_key))
        _preparing[redis_key] = task
        task.add_done_callback(lambda _: _preparing.pop(redis_key, None))
    return await asyncio.shield(task)


async def _prepare_cover(file_id: str, redis_key: str) -> bytes:
    settings = get_settings()
    raw = await _download_raw(file_id, "Cover", settings.media_max_upload_bytes)
    try:
        webp = await process_image_queued(
            raw, max_px=800, max_size_bytes=settings.media_max_upload_bytes
        )
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid image")

    try:
        await get_media_redis().set(redis_key, webp, ex=settings.media_cover_cache_ttl)
    except Exception:
        pass
    return webp


@router.get("/avatar/{telegram_id}")
async def user_avatar(
    telegram_id: int,
    request: Request,
    v: str = Query("", max_length=128),
    miniapp_user: MiniAppUser = Depends(require_current_miniapp_user),
) -> Response:
    await check_rate_limit(
        f"rate:ip:{get_real_ip(request)}:avatar_media",
        60,
        60,
        "Too many media requests. Try again later.",
    )
    if telegram_id <= 0 or telegram_id != miniapp_user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Avatar not found")

    settings = get_settings()
    redis_key = f"media:avatar:{telegram_id}:{v}:avatar"

    try:
        cached = await get_media_redis().get(redis_key)
        if cached is not None:
            return _media_response(
                cached, max_age=settings.media_avatar_cache_ttl, public=False
            )
    except Exception:
        pass

    try:
        photos = await get_web_bot().get_user_profile_photos(
            user_id=telegram_id, limit=1
        )
        if not photos or photos.total_count == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No profile photos found")
        photo = photos.photos[0][0]
        file = await get_web_bot().get_file(photo.file_id)
        if not file.file_path:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "File path not found")
        if file.file_size and file.file_size > settings.media_max_upload_bytes:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Avatar not found")
        buffer = _LimitedBytesIO(settings.media_max_upload_bytes)
        await get_web_bot().download_file(file.file_path, destination=buffer)
        raw = buffer.getvalue()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Avatar fetch failed")

    try:
        webp = await process_image_queued(
            raw, max_px=100, max_size_bytes=settings.media_max_upload_bytes
        )
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Avatar not found")

    try:
        await get_media_redis().set(redis_key, webp, ex=settings.media_avatar_cache_ttl)
    except Exception:
        pass

    return _media_response(webp, max_age=settings.media_avatar_cache_ttl, public=False)


async def _download_raw(file_id: str, label: str, max_size_bytes: int) -> bytes:
    try:
        bot = get_web_bot()
        file = await bot.get_file(file_id)
        if not file.file_path:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} not found")
        if file.file_size and file.file_size > max_size_bytes:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                f"{label} is too large to cache",
            )
        buffer = _LimitedBytesIO(max_size_bytes)
        await bot.download_file(file.file_path, destination=buffer)
        return buffer.getvalue()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} fetch failed")


def _media_response(
    data: bytes, *, max_age: int, immutable: bool = False, public: bool = True
) -> Response:
    cache_control = f"{'public' if public else 'private'}, max-age={max_age}"
    if immutable:
        cache_control = f"{cache_control}, immutable"
    return Response(
        data,
        media_type="image/webp",
        headers={
            "Cache-Control": cache_control,
            "X-Content-Type-Options": "nosniff",
        },
    )
