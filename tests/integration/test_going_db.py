import os
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")

from aiogram.exceptions import TelegramNetworkError  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

import app.web.routers.flutter_going as router  # noqa: E402
from app.models.enums import EventStatus, ReminderStatus  # noqa: E402
from app.models.event_notice import EventNotice  # noqa: E402
from app.models.reminder import Reminder  # noqa: E402
from app.services.catalog.events import (  # noqa: E402
    apply_moderation_transition,
    delete_event_completely,
)
from app.services.social.going import going_ids, start_going  # noqa: E402
from app.services.reminder_delivery import (  # noqa: E402
    deliver_notice,
    get_due_notice,
)
from app.services.reminders import (  # noqa: E402
    event_start,
    schedule_reminder_offset,
)
from app.web.schemas import FlutterGoingChange  # noqa: E402

pytestmark = pytest.mark.anyio


@pytest.fixture
def world(db_session, make_user, make_category, make_event):
    class World:
        async def start(self, session, **event):
            self.session = session
            self.owner = await make_user(session, telegram_id=1)
            self.user = await make_user(session, telegram_id=2)
            self.category = await make_category(session)
            self.event = await self.publish(**event)

        async def publish(self, **event):
            return await make_event(
                self.session,
                self.owner,
                self.category,
                **{"status": EventStatus.APPROVED.value, **event},
            )

        async def sync(self, user=None, **change):
            with (
                patch.object(router, "check_rate_limit", AsyncMock()),
                patch.object(router, "tell_favorite_changed", AsyncMock()) as told,
                patch.object(self.session, "commit", self.session.flush),
            ):
                answer = await router.sync_going(
                    FlutterGoingChange(**change), user or self.user, self.session
                )
            self.told = told
            return answer

        async def reminders(self):
            rows = await self.session.scalars(
                select(Reminder)
                .order_by(Reminder.remind_at)
                .execution_options(populate_existing=True)
            )
            zone = event_start(self.event).tzinfo
            return [
                (row.remind_at.astimezone(zone).strftime("%d %H:%M"), row.status)
                for row in rows
            ]

        async def move(self, **change):
            draft = await self.publish(
                status=EventStatus.PENDING.value,
                parent_event_id=self.event.id,
                **change,
            )
            await apply_moderation_transition(
                self.session, draft, EventStatus.APPROVED, self.owner
            )

        async def notices(self):
            return await self.session.scalar(select(func.count(EventNotice.id)))

    return World()


async def test_both_sides_share_one_list(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await start_going(session, world.user, world.event)
        second = await world.publish(title="Second", event_time=time(9))
        answer = await world.sync(add=[second.id])
        assert set(answer.event_ids) == {world.event.id, second.id}
        assert {event.title for event in answer.events} == {"Robotics Night", "Second"}
        assert world.told.await_count == 1

        # sent once more after a lost answer
        await world.sync(add=[second.id])
        world.told.assert_not_awaited()
        answer = await world.sync(remove=[world.event.id])
        assert answer.event_ids == [second.id]


async def test_an_event_taken_down_is_still_listed_but_not_shown(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.sync(add=[world.event.id])
        world.event.status = EventStatus.CANCELLED.value
        await session.flush()
        answer = await world.sync()
        assert answer.event_ids == [world.event.id]
        assert answer.events == []
        hidden = await world.publish(status=EventStatus.PENDING.value)
        answer = await world.sync(add=[hidden.id, 999_999])
        assert answer.event_ids == [world.event.id]


async def test_telegram_reminds_only_those_who_chose_it(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.sync(add=[world.event.id])
        assert await world.reminders() == []

        answer = await world.sync(reminders_from="telegram")
        assert answer.reminders_from == "telegram"
        wanted = [
            ("30 18:00", "scheduled"),
            ("01 09:00", "scheduled"),
            ("01 17:00", "scheduled"),
        ]
        assert await world.reminders() == wanted
        await world.sync(remove=[world.event.id])
        assert await world.reminders() == []
        await world.sync(add=[world.event.id])
        assert await world.reminders() == wanted
        await world.sync(reminders_from="numer")
        assert await world.reminders() == []


async def test_an_own_reminder_outlives_the_choice(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await schedule_reminder_offset(session, world.user, world.event, 60)
        await world.sync(add=[world.event.id], reminders_from="telegram")
        assert len(await world.reminders()) == 3
        await world.sync(reminders_from="numer")
        assert await world.reminders() == [("01 17:00", "scheduled")]


async def test_without_telegram_reminders_stay_in_numer(world, db_session, make_user):
    async with db_session() as session:
        await world.start(session)
        user = await make_user(session, telegram_id=-5)
        with pytest.raises(HTTPException) as error:
            await world.sync(user, reminders_from="telegram")
        assert error.value.status_code == 409
        answer = await world.sync(user, add=[world.event.id])
        assert (answer.reminders_from, answer.telegram_linked) == ("numer", False)


async def test_moved_events_move_reminders_and_tell_once(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await start_going(session, world.owner, world.event)
        await world.sync(add=[world.event.id], reminders_from="telegram")
        evening = await session.scalar(
            select(Reminder).order_by(Reminder.remind_at).limit(1)
        )
        evening.status = ReminderStatus.SENT.value
        await session.flush()

        await world.move(title="Only the title")
        assert await world.notices() == 0
        assert ("30 18:00", "sent") in await world.reminders()

        await world.move(event_date=date(2099, 5, 8), event_time=time(10))
        assert await world.reminders() == [
            ("07 18:00", "scheduled"),
            ("08 09:00", "scheduled"),
        ]
        await world.move(
            event_date=date(2099, 5, 8), event_time=time(10), location="Block D"
        )
        # one for the person who goes, none for the one who moved it
        assert await world.notices() == 1

        bot = AsyncMock()
        bot.me.return_value = SimpleNamespace(username="nu_events_bot")
        bot.send_message.side_effect = TelegramNetworkError(method=None, message="no")
        notice = await get_due_notice(session)
        await deliver_notice(bot, session, notice, datetime.now(UTC))
        await session.flush()
        assert await get_due_notice(session) is None
        assert await world.notices() == 1

        bot.send_message.side_effect = None
        await deliver_notice(bot, session, notice, datetime.now(UTC))
        await session.flush()
        assert await world.notices() == 0
        chat, text = bot.send_message.await_args.args
        assert chat == 2
        assert "Block D" in text and "10:00" in text


async def test_a_cancelled_event_is_told_and_an_outdated_notice_is_dropped(
    world, db_session
):
    async with db_session() as session:
        await world.start(session)
        await world.sync(add=[world.event.id])
        await world.move(event_time=time(12), event_end_time=time(13))
        await delete_event_completely(session, None, world.event.id)
        notice = await get_due_notice(session)
        assert notice.kind == "cancelled"
        assert await world.notices() == 1
        bot = AsyncMock()
        await deliver_notice(bot, session, notice, datetime.now(UTC))
        assert "Cancelled" in bot.send_message.await_args.args[1]
        assert bot.send_message.await_args.kwargs["reply_markup"] is None

        other = await world.publish(title="Back again")
        session.add(
            EventNotice(user_id=world.user.id, event_id=other.id, kind="cancelled")
        )
        await session.flush()
        bot.send_message.reset_mock()
        await deliver_notice(
            bot, session, await get_due_notice(session), datetime.now(UTC)
        )
        bot.send_message.assert_not_awaited()


async def test_a_past_event_tells_nobody(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.sync(add=[world.event.id])
        world.event.event_date = datetime.now(UTC).date() - timedelta(days=2)
        await session.flush()
        await delete_event_completely(session, None, world.event.id)
        assert await world.notices() == 0
        assert await going_ids(session, world.user) == [world.event.id]
