import asyncio
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from PIL import Image

from app.web.routers import media


class FakeRedis:
    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value


@pytest.fixture
def limits(monkeypatch):
    counted = []

    async def count(key, limit, window, detail):
        counted.append((key.rsplit(":", 1)[1], limit))

    redis = FakeRedis()
    event = SimpleNamespace(poster_file_id="file")
    monkeypatch.setattr(media, "check_rate_limit", count)
    monkeypatch.setattr(media, "get_real_ip", lambda _: "campus")
    monkeypatch.setattr(media, "get_media_redis", lambda: redis)
    monkeypatch.setattr(media, "validate_public_token", lambda token: token)
    monkeypatch.setattr(
        media, "get_event_by_public_token", AsyncMock(return_value=event)
    )
    return counted


def _photo() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (1200, 600), "blue").save(buffer, "JPEG")
    return buffer.getvalue()


async def _ask(session):
    return await media.event_cover("token", SimpleNamespace(), session)


def test_students_who_open_a_new_cover_together_share_one_download(limits, monkeypatch):
    downloads = 0

    async def download(*_):
        nonlocal downloads
        downloads += 1
        await asyncio.sleep(0.02)
        return _photo()

    monkeypatch.setattr(media, "_download_raw", download)
    session = AsyncMock()

    async def run():
        first = await asyncio.gather(*(_ask(session) for _ in range(20)))
        limits.clear()
        return first, await _ask(session)

    together, later = asyncio.run(run())
    assert downloads == 1
    assert {answer.body for answer in together} == {later.body}
    assert later.media_type == "image/webp"
    assert later.headers["content-length"] == str(len(later.body))
    # a cached cover counts only against the wide limit
    assert limits == [("cover_media", 3000)]
    session.close.assert_awaited()


def test_a_failed_cover_is_asked_for_again(limits, monkeypatch):
    answers = [HTTPException(404, "Cover fetch failed"), _photo()]
    monkeypatch.setattr(media, "_download_raw", AsyncMock(side_effect=answers))

    async def run():
        with pytest.raises(HTTPException):
            await _ask(AsyncMock())
        return await _ask(AsyncMock())

    assert asyncio.run(run()).status_code == 200


def test_somebody_who_leaves_does_not_stop_the_download_for_others(limits, monkeypatch):
    async def download(*_):
        await asyncio.sleep(0.05)
        return _photo()

    monkeypatch.setattr(media, "_download_raw", download)

    async def run():
        leaving = asyncio.create_task(_ask(AsyncMock()))
        await asyncio.sleep(0.01)
        staying = asyncio.create_task(_ask(AsyncMock()))
        await asyncio.sleep(0.01)
        leaving.cancel()
        return await staying

    assert asyncio.run(run()).status_code == 200
