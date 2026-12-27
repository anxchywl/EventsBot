from __future__ import annotations

import io
import logging
import secrets

from app.config import get_settings
from app.db.redis import get_media_redis, get_redis
from app.services.catalog.image_processing import (
    _detect_image_format,
    process_image,
    process_image_queued,
)
from app.web.telegram import get_web_bot

logger = logging.getLogger(__name__)

# archived source resolution before serving cache resize
_STORAGE_MAX_PX = 1280

_STAGING_PREFIX = "cover:staging:"
_STAGING_BYTES_PREFIX = "cover:staging:bytes:"

# declared types must agree with magic bytes
_FORMAT_TO_MIME = {
    "jpeg": frozenset({"image/jpeg", "image/jpg", "image/pjpeg"}),
    "png": frozenset({"image/png"}),
    "webp": frozenset({"image/webp"}),
}
_FORMAT_TO_EXT = {
    "jpeg": frozenset({".jpg", ".jpeg"}),
    "png": frozenset({".png"}),
    "webp": frozenset({".webp"}),
}
_ALLOWED_MIME = frozenset().union(*_FORMAT_TO_MIME.values())
_ALLOWED_EXT = frozenset().union(*_FORMAT_TO_EXT.values())


class CoverUploadError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail

    @property
    def code(self) -> str:
        if self.status_code == 413:
            return "cover_too_large"
        # telegram or its settings, trying again can help
        return "cover_failed" if self.status_code >= 500 else "cover_unsupported"


def _extension(filename: str | None) -> str:
    # client filenames are never stored
    if not filename or "." not in filename:
        return ""
    return "." + filename.rsplit(".", 1)[1].lower()


def validate_cover_bytes(
    raw: bytes, filename: str | None, content_type: str | None
) -> bytes:
    settings = get_settings()

    if not raw:
        raise CoverUploadError(400, "The selected file is empty.")
    if len(raw) > settings.media_max_upload_bytes:
        raise CoverUploadError(413, "Image is larger than the 5 MB limit.")

    ext = _extension(filename)
    if ext not in _ALLOWED_EXT:
        raise CoverUploadError(415, "Only JPEG, PNG or WebP images are accepted.")

    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype not in _ALLOWED_MIME:
        raise CoverUploadError(415, "Unsupported image content type.")

    detected = _detect_image_format(raw)
    if detected is None:
        raise CoverUploadError(415, "The file is not a recognised image.")

    # reject type spoofing before pillow parses bytes
    if ctype not in _FORMAT_TO_MIME[detected] or ext not in _FORMAT_TO_EXT[detected]:
        raise CoverUploadError(415, "File type does not match its contents.")

    try:
        # re-encoding drops exif and embedded payloads
        return process_image(
            raw,
            max_px=_STORAGE_MAX_PX,
            max_size_bytes=settings.media_max_upload_bytes,
            output_format="JPEG",
        )
    except ValueError as exc:
        if "pixel" in str(exc).lower():
            raise CoverUploadError(413, "Image dimensions are too large.") from exc
        raise CoverUploadError(422, "The image is corrupt or unreadable.") from exc


async def store_cover(webp_or_jpeg: bytes) -> tuple[str, int]:
    from aiogram.types import BufferedInputFile

    settings = get_settings()
    if settings.media_storage_chat_id is None:
        raise CoverUploadError(503, "Cover uploads are not configured.")

    try:
        message = await get_web_bot().send_photo(
            chat_id=settings.media_storage_chat_id,
            photo=BufferedInputFile(webp_or_jpeg, filename="cover.jpg"),
        )
    except Exception as exc:
        logger.warning("cover storage send failed: %s", exc)
        raise CoverUploadError(502, "Could not store the cover. Please retry.") from exc

    if not message.photo:
        # a photoless message is unusable; drop it so it does not orphan
        await delete_stored_cover_message(message.message_id)
        raise CoverUploadError(502, "Cover storage returned no photo.")
    # the message id lets callers delete this image if the cover is never
    # persisted (revalidation fails, or the owning DB transaction rolls back)
    return message.photo[-1].file_id, message.message_id


async def delete_stored_cover_message(message_id: int | None) -> None:
    # best-effort removal of a storage-channel message whose cover was sent but
    # never persisted, so orphaned images do not accumulate in the channel.
    if not message_id:
        return
    settings = get_settings()
    if settings.media_storage_chat_id is None:
        return
    try:
        await get_web_bot().delete_message(
            chat_id=settings.media_storage_chat_id,
            message_id=message_id,
        )
    except Exception as exc:
        logger.warning(
            "failed to delete orphaned cover message %s: %s", message_id, exc
        )


async def revalidate_stored_cover(file_id: str) -> bool:
    # verify telegram hosts a retrievable image before persisting the id
    settings = get_settings()
    try:
        bot = get_web_bot()
        file = await bot.get_file(file_id)
        if not file.file_path:
            return False
        if file.file_size and file.file_size > settings.media_max_upload_bytes:
            return False
        buffer = io.BytesIO()
        await bot.download_file(file.file_path, destination=buffer)
        await process_image_queued(
            buffer.getvalue(),
            _STORAGE_MAX_PX,
            settings.media_max_upload_bytes,
        )
        return True
    except Exception:
        return False


async def stage_cover_bytes(clean: bytes, user_id: int) -> str:
    # delay telegram storage until submit
    token = secrets.token_urlsafe(24)
    await _stage(token, clean, user_id)
    return token


async def _stage(token: str, clean: bytes, user_id: int) -> None:
    ttl = get_settings().media_cover_staging_ttl
    await get_redis().set(f"{_STAGING_PREFIX}{token}", str(user_id), ex=ttl)
    await get_media_redis().set(f"{_STAGING_BYTES_PREFIX}{token}", clean, ex=ttl)


async def consume_and_store_cover(
    token: str, user_id: int, *, sent_messages: list[int] | None = None
) -> str | None:
    # foreign tokens must not bind images to another user's event
    if not token:
        return None
    meta_key = f"{_STAGING_PREFIX}{token}"
    bytes_key = f"{_STAGING_BYTES_PREFIX}{token}"
    try:
        owner = await get_redis().eval(
            "local owner = redis.call('get', KEYS[1]); "
            "if owner == ARGV[1] then redis.call('del', KEYS[1]); return owner; end; "
            "return false",
            1,
            meta_key,
            str(user_id),
        )
    except Exception:
        return None
    if owner is None or owner != str(user_id):
        return None
    try:
        data = await get_media_redis().get(bytes_key)
    except Exception:
        data = None
    # prevent replaying the same upload
    try:
        await get_media_redis().delete(bytes_key)
    except Exception:
        pass
    if not data:
        return None
    try:
        file_id, message_id = await store_cover(data)
        if not await revalidate_stored_cover(file_id):
            # the image is in the channel but will never be persisted — remove it
            # before surfacing the error so it does not orphan
            await delete_stored_cover_message(message_id)
            raise CoverUploadError(502, "Cover could not be verified. Please retry.")
    except Exception:
        # the same token has to work when the person tries again
        await _stage(token, data, user_id)
        raise
    # hand the caller the storage message id so it can clean up if the DB
    # transaction that references this file_id later fails to commit
    if sent_messages is not None:
        sent_messages.append(message_id)
    return file_id


async def bust_cover_cache(file_id: str) -> None:
    try:
        await get_media_redis().delete(f"media:cover:{file_id}:cover")
    except Exception:
        pass
