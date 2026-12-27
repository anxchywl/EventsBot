import os

os.environ.setdefault("BOT_TOKEN", "123456:test-token")

import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.models.analytics import EventAnalytics  # noqa: E402
from app.models.chat import Chat, ChatCategorySetting, DashboardMessage  # noqa: E402
from app.services.telegram.chats import get_chat_by_telegram_id, migrate_chat  # noqa: E402

OLD_ID = -4001
NEW_ID = -1004001


async def _chat(session, telegram_chat_id, **kw):
    chat = Chat(telegram_chat_id=telegram_chat_id, chat_type="group", **kw)
    session.add(chat)
    await session.flush()
    return chat


@pytest.mark.anyio
async def test_migration_keeps_settings_under_the_new_id(
    db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        category = await make_category(session)
        event = await make_event(session, await make_user(session), category)
        chat = await _chat(
            session, OLD_ID, categories_selected=True, setup_message_id=9
        )
        session.add(
            ChatCategorySetting(
                chat_id=chat.id, category_id=category.id, is_enabled=False
            )
        )
        session.add(DashboardMessage(chat_id=chat.id, message_id=12))
        session.add(EventAnalytics(event_id=event.id, action="open", chat_id=OLD_ID))
        await session.flush()

        moved, orphan = await migrate_chat(session, OLD_ID, NEW_ID)

        assert orphan is None
        assert moved.id == chat.id
        assert moved.telegram_chat_id == NEW_ID
        assert moved.chat_type == "supergroup"
        assert moved.categories_selected is True
        assert moved.setup_message_id is None
        setting = await session.scalar(
            select(ChatCategorySetting).where(ChatCategorySetting.chat_id == chat.id)
        )
        assert setting.is_enabled is False
        assert (
            await session.scalar(
                select(DashboardMessage).where(DashboardMessage.chat_id == chat.id)
            )
            is None
        )
        analytics = await session.scalar(
            select(EventAnalytics).where(EventAnalytics.event_id == event.id)
        )
        assert analytics.chat_id == NEW_ID
        assert await get_chat_by_telegram_id(session, OLD_ID) is None


@pytest.mark.anyio
async def test_migration_replaces_a_row_the_supergroup_already_got(db_session):
    async with db_session() as session:
        old = await _chat(session, OLD_ID, categories_selected=True)
        duplicate = await _chat(session, NEW_ID, setup_message_id=31)
        duplicate_id = duplicate.id

        moved, orphan = await migrate_chat(session, OLD_ID, NEW_ID)

        assert moved.id == old.id
        assert orphan == 31
        assert await session.get(Chat, duplicate_id) is None


@pytest.mark.anyio
async def test_second_notice_finds_the_moved_chat(db_session):
    async with db_session() as session:
        old = await _chat(session, OLD_ID)
        await migrate_chat(session, OLD_ID, NEW_ID)

        again, _ = await migrate_chat(session, OLD_ID, NEW_ID)

        assert again.id == old.id
        assert await migrate_chat(session, -1, -2) == (None, None)
