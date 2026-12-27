from __future__ import annotations

import asyncio

from sqlalchemy import BigInteger, Text, cast, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import EventStatus
from app.models.event import Event, EventCategory

MAX_PAGES = 64

_version: str | None = None
_pages: dict[tuple, bytes] = {}
building = asyncio.Lock()


# xmin moves with every committed change of a row, so no writer has to remember this list
async def approved_events_version(session: AsyncSession) -> str:
    count, events, categories = (
        await session.execute(
            select(
                func.count(),
                _sum_of(Event.__tablename__, Event.id),
                _sum_of(EventCategory.__tablename__, EventCategory.id),
            )
            .select_from(Event)
            .join(Event.category)
            .where(Event.status == EventStatus.APPROVED.value)
        )
    ).one()
    return f"{count}:{events}:{categories}"


def _sum_of(table: str, row_id):
    row = cast(literal_column(f"{table}.xmin"), Text) + ":" + cast(row_id, Text)
    return func.coalesce(func.sum(func.hashtextextended(row, cast(0, BigInteger))), 0)


def cached_page(version: str, key: tuple) -> bytes | None:
    return _pages.get(key) if version == _version else None


def keep_page(version: str, key: tuple, page: bytes) -> None:
    global _version
    if version != _version or len(_pages) >= MAX_PAGES:
        _pages.clear()
        _version = version
    _pages[key] = page
