import os
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")

from sqlalchemy import select  # noqa: E402

import app.handlers.review as handler  # noqa: E402
import app.web.routers.flutter_events as fe  # noqa: E402
from app.models.enums import EventStatus  # noqa: E402
from app.models.event_notice import EventNotice  # noqa: E402
from app.services.reminder_delivery import (  # noqa: E402
    deliver_notice,
    get_due_notice,
)
from app.services.catalog.review import (  # noqa: E402
    ask_moderators,
    find_moderator,
    remember_moderator,
    review_stamp,
    review_text,
)

pytestmark = pytest.mark.anyio


class State:
    def __init__(self):
        self.name, self.data = None, {}

    async def set_state(self, name):
        self.name = name

    async def set_data(self, data):
        self.data = data

    async def get_data(self):
        return self.data

    async def clear(self):
        self.name, self.data = None, {}


@pytest.fixture
def world(db_session, make_user, make_category, make_event):
    class World:
        async def start(self, session, **event):
            self.session, self.bot, self.state = session, AsyncMock(), State()
            self.author = await make_user(session, telegram_id=1)
            self.mod = await make_user(session, telegram_id=2)
            self.mod.moderates_until = datetime.now(UTC) + timedelta(days=1)
            self.other = await make_user(session, telegram_id=3)
            self.category = await make_category(session)
            self.event = await self.submit(**event)

        async def submit(self, **event):
            event = await make_event(
                self.session,
                self.author,
                self.category,
                **{"status": EventStatus.PENDING.value, **event},
            )
            await self.session.refresh(event, ["category"])
            return event

        def _quiet(self):
            names = (
                "_acquire_moderation_lock",
                "_release_moderation_lock",
                "publish_miniapp_event",
                "_notify_creator",
            )
            return [
                patch.object(
                    handler, "check_bot_rate_limit", AsyncMock(return_value=True)
                ),
                patch.object(self.session, "commit", self.session.flush),
                *(patch.object(fe, name, AsyncMock()) for name in names),
            ]

        async def run(self, work):
            patches = self._quiet()
            for item in patches:
                item.start()
            try:
                await work
            finally:
                for item in patches:
                    item.stop()

        async def press(self, action, event=None, by=2, stamp=None):
            event = event or self.event
            card = AsyncMock(message_id=50, reply_markup=object())
            card.reply.return_value = SimpleNamespace(message_id=51)
            callback = AsyncMock()
            callback.message = card
            callback.from_user = SimpleNamespace(id=by, language_code="en")
            callback.data = f"review:{action}:{event.id}:{stamp or review_stamp(event)}"
            await self.run(handler.press(callback, self.state, self.session, self.bot))
            return card, callback

        async def reply(self, text, to=51):
            message = AsyncMock(text=text)
            message.chat = SimpleNamespace(id=2)
            message.from_user = SimpleNamespace(id=2, language_code="en")
            message.reply_to_message = SimpleNamespace(message_id=to)
            await self.run(
                handler.take_comment(message, self.state, self.session, self.bot)
            )
            return message

    return World()


async def test_only_moderators_get_a_new_request(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await ask_moderators(session, world.event)
        await ask_moderators(session, world.event)
        asked = (await session.scalars(select(EventNotice.user_id))).all()
        assert asked == [world.mod.id]

        await deliver_notice(
            world.bot, session, await get_due_notice(session), datetime.now(UTC)
        )
        await session.flush()
        assert await get_due_notice(session) is None
        chat, text = world.bot.send_message.await_args.args
        assert chat == 2
        assert "Robotics Night" in text and "18:00–20:00" in text


async def test_a_request_decided_before_it_was_sent_is_dropped(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await ask_moderators(session, world.event)
        world.event.status = EventStatus.APPROVED.value
        await deliver_notice(
            world.bot, session, await get_due_notice(session), datetime.now(UTC)
        )
        world.bot.send_message.assert_not_awaited()


async def test_approve_publishes_and_the_next_press_says_who_did(world, db_session):
    async with db_session() as session:
        await world.start(session)
        card, _ = await world.press("approve")
        assert world.event.status == EventStatus.APPROVED.value
        card.edit_reply_markup.assert_awaited_once()

        world.other.moderates_until = datetime.now(UTC) + timedelta(days=1)
        await session.flush()
        card, callback = await world.press("reject", by=3)
        assert callback.answer.await_args.args[0] == (
            f"Approved · {world.mod.first_name}"
        )
        assert world.event.status == EventStatus.APPROVED.value


async def test_others_and_former_moderators_decide_nothing(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.press("approve", by=3)
        world.mod.moderates_until = datetime.now(UTC) - timedelta(seconds=1)
        await session.flush()
        await world.press("approve")
        assert world.event.status == EventStatus.PENDING.value


async def test_a_comment_has_to_answer_the_question(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.press("changes")
        assert world.event.status == EventStatus.PENDING.value
        await world.reply("a message about something else", to=7)
        await world.reply("x" * 501)
        assert world.event.status == EventStatus.PENDING.value
        await world.reply("Move it to Friday")
        assert world.event.status == EventStatus.NEEDS_CHANGES.value
        assert world.event.moderation_note == "Move it to Friday"
        assert world.state.name is None


async def test_a_request_changed_since_is_shown_again(world, db_session):
    async with db_session() as session:
        await world.start(session)
        old = review_stamp(world.event)
        world.event.description = "Something else entirely"
        await session.flush()
        await world.press("approve", stamp=old)
        assert world.event.status == EventStatus.PENDING.value
        assert "Something else" in world.bot.send_message.await_args.args[1]

        await world.press("reject")
        world.event.title = "Another title"
        await session.flush()
        await world.reply("No")
        assert world.event.status == EventStatus.PENDING.value


async def test_a_change_of_a_published_event_is_merged(world, db_session):
    async with db_session() as session:
        await world.start(session, status=EventStatus.APPROVED.value)
        draft = await world.submit(
            parent_event_id=world.event.id, event_date=date(2099, 6, 1)
        )
        assert "Change of a published event" in review_text(draft, "en")
        await world.press("approve", draft)
        assert world.event.event_date == date(2099, 6, 1)
        assert world.event.status == EventStatus.APPROVED.value


async def test_a_refused_decision_keeps_the_buttons(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.submit(status=EventStatus.APPROVED.value, title="In the way")
        with patch.object(session, "rollback", AsyncMock()):
            card, _ = await world.press("approve")
        assert card.reply.await_args.args[0] == "This place is taken at that time."
        card.edit_reply_markup.assert_not_awaited()


async def test_the_role_is_remembered_for_two_weeks(world, db_session):
    async with db_session() as session:
        await world.start(session)
        user = world.other
        assert await find_moderator(session, 3) is None
        assert remember_moderator(user, True)
        assert not remember_moderator(user, True)
        await session.flush()
        assert (await find_moderator(session, 3)).id == user.id
        user.is_blocked = True
        await session.flush()
        assert await find_moderator(session, 3) is None
        assert remember_moderator(user, False)
        assert user.moderates_until is None


async def test_a_long_request_with_a_picture_fits_a_caption(world, db_session):
    async with db_session() as session:
        await world.start(session, title="<b>&" * 25, location="Б" * 100)
        event = world.event
        event.description = "&" * 1000
        event.materials = event.it_equipment = "<" * 500
        event.poster_file_id = "cover"
        await ask_moderators(session, event)
        await deliver_notice(
            world.bot, session, await get_due_notice(session), datetime.now(UTC)
        )
        sent = world.bot.send_photo.await_args or world.bot.send_message.await_args
        text = sent.kwargs.get("caption") or sent.args[1]
        assert len(text) <= (1024 if "caption" in sent.kwargs else 4096)
