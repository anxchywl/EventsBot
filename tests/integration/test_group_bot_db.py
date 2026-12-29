import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, create_autospec, patch

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")

from aiogram import Bot  # noqa: E402
from aiogram.enums import ChatMemberStatus  # noqa: E402
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.handlers import group_settings as settings  # noqa: E402
from app.handlers import group_setup as setup  # noqa: E402
from app.localization import t  # noqa: E402
from app.models.chat import Chat, DashboardMessage  # noqa: E402
from app.models.enums import EventStatus  # noqa: E402
from app.models.event_sync import EventSyncJob  # noqa: E402
from app.services.telegram.category_choice import (  # noqa: E402
    load_category_selection,
    pack_ids,
    unpack_ids,
)
from app.services.telegram.chats import (  # noqa: E402
    connected_group_status,
    get_chat_by_telegram_id,
)
from app.services.telegram.dashboard_view import SETTINGS_OPEN  # noqa: E402

pytestmark = pytest.mark.anyio

GROUP = -4001
ADMIN = 5
MEMBER = 6


def refusal(text):
    return TelegramBadRequest(method=None, message=text)


def member(status=ChatMemberStatus.MEMBER, **rights):
    return SimpleNamespace(status=status, **rights)


def person(user_id=ADMIN, language="en"):
    return SimpleNamespace(
        id=user_id,
        is_bot=False,
        username=None,
        first_name="Aru",
        last_name=None,
        language_code=language,
    )


def tg_chat(chat_id=GROUP, kind="supergroup"):
    return SimpleNamespace(id=chat_id, type=kind, title="Club", username=None)


class Group:
    def __init__(self):
        ids = iter(range(100, 200))

        async def sent(**_kwargs):
            return SimpleNamespace(message_id=next(ids))

        # the real signatures, a missing chat id must fail here and not in telegram
        self.bot = create_autospec(Bot, instance=True)
        self.bot.id = 1
        self.bot.me.return_value = SimpleNamespace(username="nu_events_bot")
        self.bot.send_rich_message.side_effect = sent
        self.bot.send_message.side_effect = sent
        self.bot.get_chat.return_value = tg_chat()
        self.bot.get_chat_member.return_value = member()
        self.bot.get_chat_member_count.return_value = 3
        self.bot.get_chat_administrators.return_value = [
            SimpleNamespace(user=SimpleNamespace(id=ADMIN))
        ]

    async def present(self, session, new=None, chat=None):
        new = new or member()
        self.bot.get_chat_member.return_value = new
        update = SimpleNamespace(
            chat=chat or tg_chat(), from_user=person(), new_chat_member=new
        )
        await setup.handle_bot_present(update, self.bot, session)
        return await get_chat_by_telegram_id(session, update.chat.id)

    def message(self, user_id=ADMIN, ephemeral=None, sender_chat=None):
        return SimpleNamespace(
            chat=tg_chat(),
            from_user=person(user_id),
            sender_chat=sender_chat,
            message_id=0 if ephemeral else 41,
            ephemeral_message_id=ephemeral,
        )

    async def press(self, session, handler, data, user_id=ADMIN):
        callback = SimpleNamespace(
            id="press",
            data=data,
            from_user=person(user_id),
            message=SimpleNamespace(
                chat=tg_chat(), message_id=0, ephemeral_message_id=9
            ),
            answer=AsyncMock(),
        )
        await handler(callback, self.bot, session)
        return callback.answer

    def lists(self):
        return [
            call.kwargs["rich_message"].html
            for call in self.bot.send_rich_message.await_args_list
        ]


@pytest.fixture
def group():
    allowed = AsyncMock(return_value=True)
    with (
        patch.object(setup, "check_bot_rate_limit", allowed),
        patch.object(settings, "check_bot_rate_limit", allowed),
    ):
        value = Group()
        value.allowed = allowed
        yield value


async def list_id(session, chat):
    return await session.scalar(
        select(DashboardMessage.message_id).where(DashboardMessage.chat_id == chat.id)
    )


def data_of(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


async def test_a_plain_member_posts_the_list_at_once(
    group, db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        category = await make_category(session)
        await make_event(
            session,
            await make_user(session),
            category,
            status=EventStatus.APPROVED.value,
            title="Chess night",
        )

        chat = await group.present(session)

        [html] = group.lists()
        assert "Chess night" in html and SETTINGS_OPEN in html
        assert chat.categories_selected
        assert await list_id(session, chat) == 100
        await session.refresh(chat, ["dashboard_message"])
        assert connected_group_status(chat) == "active"
        group.bot.pin_chat_message.assert_not_awaited()
        group.bot.send_message.assert_not_awaited()


async def test_other_rights_never_post_a_second_list(group, db_session):
    async with db_session() as session:
        await group.present(session)
        await group.present(
            session, member(ChatMemberStatus.ADMINISTRATOR, can_pin_messages=True)
        )

        assert len(group.lists()) == 1
        assert group.bot.pin_chat_message.await_args.kwargs["message_id"] == 100


async def test_a_muted_bot_waits_and_posts_when_it_may_write(group, db_session):
    async with db_session() as session:
        muted = member(ChatMemberStatus.RESTRICTED, can_send_messages=False)
        chat = await group.present(session, muted)
        assert group.lists() == []
        assert connected_group_status(chat) == "missing_permissions"

        await group.present(session)
        assert len(group.lists()) == 1


async def test_a_channel_is_only_recorded(group, db_session):
    async with db_session() as session:
        chat = await group.present(
            session,
            member(ChatMemberStatus.ADMINISTRATOR, can_post_messages=True),
            tg_chat(-9, "channel"),
        )
        assert chat is not None
        assert not chat.categories_selected
        assert group.lists() == []


async def test_a_failed_post_keeps_the_group(group, db_session):
    async with db_session() as session:
        group.bot.send_rich_message.side_effect = TelegramNetworkError(
            method=None, message="down"
        )
        chat = await group.present(session)
        assert chat.is_active and chat.categories_selected
        assert await list_id(session, chat) is None


async def test_repeated_adds_stop_posting(group, db_session):
    async with db_session() as session:
        group.allowed.return_value = False
        assert await group.present(session) is not None
        assert group.lists() == []


async def test_events_are_shown_to_the_sender_alone(group, db_session):
    async with db_session() as session:
        message = group.message(MEMBER, ephemeral=77)
        await settings.handle_events_command(message, group.bot, session)

        call = group.bot.send_rich_message.await_args.kwargs
        assert call["reply_parameters"].ephemeral_message_id == 77
        assert call["ephemeral_message_parameters"].receiver_user_id == MEMBER
        assert SETTINGS_OPEN not in call["rich_message"].html


async def test_events_from_an_old_app_are_answered_openly_but_not_for_ever(
    group, db_session
):
    async with db_session() as session:
        await settings.handle_events_command(group.message(MEMBER), group.bot, session)
        call = group.bot.send_rich_message.await_args.kwargs
        assert call["reply_parameters"].message_id == 41
        assert "ephemeral_message_parameters" not in call

        group.allowed.return_value = False
        await settings.handle_events_command(group.message(MEMBER), group.bot, session)
        assert len(group.lists()) == 1


async def test_settings_open_for_admins_only(group, db_session):
    async with db_session() as session:
        await settings.handle_settings_command(
            group.message(MEMBER, ephemeral=7), group.bot, session
        )
        refused = group.bot.send_message.await_args.kwargs
        assert refused["text"] == t("group.admins_only", "en")
        group.bot.send_message.reset_mock()

        await settings.handle_settings_command(
            group.message(MEMBER), group.bot, session
        )
        group.bot.send_message.assert_not_awaited()

        await settings.handle_settings_command(
            group.message(ephemeral=7), group.bot, session
        )
        opened = group.bot.send_message.await_args.kwargs
        assert t("group.pin_hint", "en") in opened["text"]
        assert opened["ephemeral_message_parameters"].receiver_user_id == ADMIN


async def test_an_anonymous_admin_gets_a_button(group, db_session):
    async with db_session() as session:
        await settings.handle_settings_command(
            group.message(1087968824, sender_chat=tg_chat()), group.bot, session
        )
        call = group.bot.send_message.await_args.kwargs
        assert data_of(call["reply_markup"]) == [SETTINGS_OPEN]


async def test_the_settings_button_answers_only_the_presser(group, db_session):
    async with db_session() as session:
        await group.present(session)
        answer = await group.press(session, settings.handle_open, SETTINGS_OPEN, MEMBER)
        answer.assert_awaited_once_with(t("group.admins_only", "en"), show_alert=True)
        group.bot.send_message.assert_not_awaited()

        await group.press(session, settings.handle_open, SETTINGS_OPEN)
        call = group.bot.send_message.await_args.kwargs
        assert call["ephemeral_message_parameters"].callback_query_id == "press"


async def test_a_choice_is_kept_in_the_buttons_until_done(
    group, db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        tech = await make_category(session)
        art = await make_category(session, name="Art", slug="art")
        await make_event(
            session,
            await make_user(session),
            art,
            status=EventStatus.APPROVED.value,
            title="Gallery",
        )
        chat = await group.present(session)
        _, before = await load_category_selection(session, chat.id)

        await group.press(
            session, settings.handle_toggle, f"gs:t:{art.id}:{pack_ids(before)}"
        )
        call = group.bot.edit_ephemeral_message_reply_markup.await_args.kwargs
        assert (call["receiver_user_id"], call["ephemeral_message_id"]) == (ADMIN, 9)
        assert (await load_category_selection(session, chat.id))[1] == before
        [done] = [
            item for item in data_of(call["reply_markup"]) if item.startswith("gs:done")
        ]

        await group.press(session, settings.handle_done, done)

        after = (await load_category_selection(session, chat.id))[1]
        assert after == before - {art.id} and tech.id in after
        assert await session.scalar(select(EventSyncJob.operation)) == "categories"
        group.bot.delete_ephemeral_message.assert_awaited_once()
        edited = group.bot.edit_message_text.await_args.kwargs
        assert edited["message_id"] == 100
        assert "Gallery" not in edited["rich_message"].html
        assert len(group.lists()) == 1


async def test_done_without_a_change_only_closes(group, db_session, make_category):
    async with db_session() as session:
        await make_category(session)
        chat = await group.present(session)
        _, chosen = await load_category_selection(session, chat.id)
        await group.press(session, settings.handle_done, f"gs:done:{pack_ids(chosen)}")
        group.bot.edit_message_text.assert_not_awaited()
        group.bot.delete_ephemeral_message.assert_awaited_once()


async def test_an_old_list_that_cannot_be_deleted_says_it_moved(group, db_session):
    async with db_session() as session:
        chat = await group.present(session)
        group.bot.delete_message.side_effect = refusal("message can't be deleted")

        await group.press(session, settings.handle_repost, settings.REPOST)

        assert await list_id(session, chat) == 101
        call = group.bot.edit_message_text.await_args.kwargs
        assert call["message_id"] == 100
        assert "moved" in call["text"]


async def test_a_supergroup_keeps_one_list(group, db_session):
    async with db_session() as session:
        old = await group.present(session, chat=tg_chat(-41, "group"))
        # the new chat reports the bot before it says where it came from
        await group.present(session, chat=tg_chat(GROUP))
        assert len(group.lists()) == 2

        message = SimpleNamespace(chat=tg_chat(GROUP), migrate_from_chat_id=-41)
        await setup.handle_migrated_here(message, group.bot, session)

        [chat] = (await session.scalars(select(Chat))).all()
        assert (chat.id, chat.telegram_chat_id) == (old.id, GROUP)
        assert await list_id(session, chat) == 101
        assert len(group.lists()) == 2


def test_chosen_ids_survive_the_trip():
    assert unpack_ids(pack_ids({1, 5, 40})) == {1, 5, 40}
    assert unpack_ids(pack_ids(set())) == set()
    assert unpack_ids("nonsense") == set()
