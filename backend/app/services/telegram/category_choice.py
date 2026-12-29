from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatCategorySetting
from app.models.event import EventCategory


async def load_category_selection(
    session: AsyncSession, chat_id: int
) -> tuple[list[EventCategory], set[int]]:
    categories = await session.scalars(
        select(EventCategory)
        .where(EventCategory.is_active.is_(True))
        .order_by(EventCategory.sort_order, EventCategory.name)
    )
    enabled = await session.scalars(
        select(ChatCategorySetting.category_id).where(
            ChatCategorySetting.chat_id == chat_id,
            ChatCategorySetting.is_enabled.is_(True),
        )
    )
    return list(categories), set(enabled)


async def save_category_selection(
    session: AsyncSession,
    chat_id: int,
    enabled_ids: set[int],
    categories: list[EventCategory],
) -> None:
    rows = await session.scalars(
        select(ChatCategorySetting).where(ChatCategorySetting.chat_id == chat_id)
    )
    settings = {row.category_id: row for row in rows}
    for category in categories:
        is_enabled = category.id in enabled_ids
        if category.id in settings:
            settings[category.id].is_enabled = is_enabled
        else:
            session.add(
                ChatCategorySetting(
                    chat_id=chat_id, category_id=category.id, is_enabled=is_enabled
                )
            )


# the choice travels in the buttons, an ephemeral message may vanish at any time
def pack_ids(ids: set[int]) -> str:
    return f"{sum(1 << item for item in ids):x}"


def unpack_ids(value: str) -> set[int]:
    try:
        bits = int(value, 16)
    except ValueError:
        return set()
    return {index for index in range(bits.bit_length()) if bits >> index & 1}
