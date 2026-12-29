import os
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, create_autospec, patch

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")

from aiogram import Bot  # noqa: E402
from aiogram.exceptions import (  # noqa: E402
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
)
from sqlalchemy import select  # noqa: E402

import app.services.telegram.event_sync as event_sync  # noqa: E402
import app.web.routers.flutter_events as fe  # noqa: E402
from app.models.chat import Chat, ChatCategorySetting  # noqa: E402
from app.models.enums import EventStatus, ReminderStatus  # noqa: E402
from app.models.event import EventDetailMessage  # noqa: E402
from app.models.event_sync import EventSyncJob  # noqa: E402
from app.models.reminder import Reminder  # noqa: E402
from app.services.telegram.dashboard import create_or_update_dashboard_message  # noqa: E402
from app.services.telegram.dashboard_bus import (  # noqa: E402
    get_all_active_dashboard_chat_ids,
)
from app.services.telegram.event_sync import EventSyncWorker, _claim_next_job  # noqa: E402
from app.services.catalog.events import apply_moderation_transition  # noqa: E402
from app.services.social.going import start_going  # noqa: E402
from app.services.reminder_delivery import (  # noqa: E402
    deliver_reminder,
    reminder_text,
)
from app.services.reminders import event_start, get_due_reminders  # noqa: E402
from app.web.schemas import FlutterEventPatch  # noqa: E402

pytestmark = pytest.mark.anyio

DROPPED = TelegramNetworkError(method=None, message="dropped")


def fake_bot() -> AsyncMock:
    bot = create_autospec(Bot, instance=True)
    bot.id = 1
    bot.me.return_value = SimpleNamespace(username="nu_events_bot")
    bot.get_me.return_value = SimpleNamespace(username="nu_events_bot")
    ids = iter(range(100, 200))

    async def sent(*_args, **_kwargs):
        return SimpleNamespace(message_id=next(ids))

    bot.send_message.side_effect = sent
    bot.send_photo.side_effect = sent
    bot.send_rich_message.side_effect = sent
    return bot


@pytest.fixture
def world(db_session, make_user, make_category, make_event):
    class World:
        async def start(self, session, **event):
            self.session = session
            self.user = await make_user(session, telegram_id=1001)
            self.category = await make_category(session)
            self.event = await make_event(
                session,
                self.user,
                self.category,
                status=EventStatus.APPROVED.value,
                **event,
            )

        async def remind(self, offset=60, status=ReminderStatus.SCHEDULED):
            reminder = Reminder(
                user_id=self.user.id,
                event_id=self.event.id,
                offset_minutes=offset,
                reminder_type=f"offset_{offset}",
                remind_at=event_start(self.event) - timedelta(minutes=offset),
                status=status.value,
            )
            self.session.add(reminder)
            await self.session.flush()
            reminder.user, reminder.event = self.user, self.event
            return reminder

        async def group(self, telegram_id, bot_id=None):
            chat = Chat(
                telegram_chat_id=telegram_id,
                bot_id=bot_id,
                chat_type="supergroup",
                title="Group",
                is_active=True,
                categories_selected=True,
            )
            self.session.add(chat)
            await self.session.flush()
            self.session.add(
                ChatCategorySetting(
                    chat_id=chat.id, category_id=self.category.id, is_enabled=True
                )
            )
            await self.session.flush()
            return chat

        async def cards(self):
            rows = await self.session.scalars(select(EventDetailMessage))
            return {row.chat_id: row.message_id for row in rows}

        async def sync(self, bot, operation="approved"):
            snapshot = await event_sync.capture_event_snapshot(
                self.session, self.event.id
            )
            job = EventSyncJob(
                event_id=self.event.id,
                operation=operation,
                payload_json={"snapshot": snapshot},
                attempts=1,
            )
            self.session.add(job)
            await self.session.flush()
            await self.apply(bot, job)
            return job

        async def apply(self, bot, job):
            worker = EventSyncWorker(bot=bot, session_factory=None)
            with patch.object(event_sync, "_schedule_dashboard_refresh", AsyncMock()):
                await worker._apply_job(self.session, job)

    return World()


async def test_a_moved_event_takes_its_reminders_along(world, db_session, make_event):
    async with db_session() as session:
        await world.start(session)
        waiting = await world.remind(60)
        sent = await world.remind(1440, ReminderStatus.SENT)
        cancelled = await world.remind(30, ReminderStatus.CANCELLED)
        old = cancelled.remind_at
        draft = await make_event(
            session,
            world.user,
            world.category,
            status=EventStatus.PENDING.value,
            event_date=date(2099, 5, 8),
            event_time=time(9, 0),
            event_end_time=time(10, 0),
            parent_event_id=world.event.id,
        )
        await apply_moderation_transition(
            session, draft, EventStatus.APPROVED, world.user
        )
        for reminder in (waiting, sent, cancelled):
            await session.refresh(reminder)
        start = event_start(world.event)
        assert start.date() == date(2099, 5, 8)
        assert waiting.remind_at == start - timedelta(hours=1)
        assert sent.remind_at == start - timedelta(days=1)
        assert sent.status == ReminderStatus.SCHEDULED.value
        assert cancelled.status == ReminderStatus.CANCELLED.value
        assert cancelled.remind_at == old


async def test_an_edit_without_a_new_time_does_not_ring_again(
    world, db_session, make_event
):
    async with db_session() as session:
        await world.start(session)
        sent = await world.remind(60, ReminderStatus.SENT)
        draft = await make_event(
            session,
            world.user,
            world.category,
            title="New title",
            status=EventStatus.PENDING.value,
            parent_event_id=world.event.id,
        )
        await apply_moderation_transition(
            session, draft, EventStatus.APPROVED, world.user
        )
        await session.refresh(sent)
        assert sent.status == ReminderStatus.SENT.value


async def test_an_admin_change_moves_reminders_and_cards(world, db_session):
    async with db_session() as session:
        await world.start(session)
        reminder = await world.remind(60)
        with patch.object(session, "commit", session.flush):
            await fe.patch_event(
                world.event.id,
                FlutterEventPatch(event_time="19:00", event_end_time="20:00"),
                user=world.user,
                session=session,
            )
        await session.refresh(reminder)
        assert reminder.remind_at == event_start(world.event) - timedelta(hours=1)
        assert (await session.scalar(select(EventSyncJob))).operation == "edited"


async def test_a_dropped_connection_only_delays_the_reminder(world, db_session):
    async with db_session() as session:
        soon = datetime.now(UTC).astimezone(event_zone()) + timedelta(minutes=50)
        await world.start(
            session,
            event_date=soon.date(),
            event_time=soon.time().replace(microsecond=0),
            event_end_time=None,
            title="C_sharp *night* <b>",
        )
        reminder = await world.remind(60)
        bot = fake_bot()
        bot.send_message.side_effect = DROPPED
        now = datetime.now(UTC)
        assert (await get_due_reminders(session))[0].id == reminder.id
        await deliver_reminder(bot, session, reminder, now)
        await session.flush()
        assert reminder.status == ReminderStatus.SCHEDULED.value
        assert reminder.next_attempt_at == now + timedelta(minutes=1)
        assert not await get_due_reminders(session)

        good = fake_bot()
        await deliver_reminder(good, session, reminder, now + timedelta(minutes=1))
        assert reminder.status == ReminderStatus.SENT.value
        text = good.send_message.await_args.args[1]
        assert "<b>C_sharp *night* &lt;b&gt;</b>" in text
        assert good.send_message.await_args.kwargs["parse_mode"] == "HTML"


def event_zone():
    from zoneinfo import ZoneInfo

    from app.config import get_settings

    return ZoneInfo(get_settings().app_timezone)


@pytest.mark.parametrize(
    "error",
    [
        TelegramForbiddenError(method=None, message="bot was blocked by the user"),
        TelegramBadRequest(method=None, message="chat not found"),
    ],
)
async def test_a_refusal_is_final(world, db_session, error):
    async with db_session() as session:
        await world.start(session)
        reminder = await world.remind(60)
        bot = fake_bot()
        bot.send_message.side_effect = error
        await deliver_reminder(bot, session, reminder, datetime.now(UTC))
        assert reminder.status == ReminderStatus.FAILED.value


async def test_nothing_is_sent_once_the_event_began(world, db_session):
    async with db_session() as session:
        await world.start(session)
        reminder = await world.remind(60)
        bot = fake_bot()
        await deliver_reminder(bot, session, reminder, event_start(world.event))
        bot.send_message.assert_not_awaited()
        assert reminder.status == ReminderStatus.FAILED.value


async def test_the_text_names_the_day_in_the_language_of_the_reader(world, db_session):
    async with db_session() as session:
        await world.start(session)
        start = event_start(world.event)
        assert "Сегодня в 18:00" in reminder_text(
            world.event, "ru", start - timedelta(hours=2)
        )
        assert "Tomorrow at 18:00" in reminder_text(
            world.event, "en", start - timedelta(days=1)
        )
        assert "01.05, 18:00" in reminder_text(
            world.event, "kz", start - timedelta(days=5)
        )


async def test_a_card_that_went_out_is_not_posted_again(world, db_session):
    async with db_session() as session:
        await world.start(session)
        first, second = await world.group(-1001), await world.group(-1002)
        bot = fake_bot()
        send = bot.send_message.side_effect

        async def flaky(*args, **kwargs):
            if kwargs["chat_id"] == -1002:
                raise DROPPED
            return await send(*args, **kwargs)

        bot.send_message.side_effect = flaky
        with pytest.raises(event_sync.EventSyncDeliveryError):
            await world.sync(bot)
        assert set(await world.cards()) == {first.id}

        job = await session.scalar(select(EventSyncJob))
        bot.send_message.side_effect = send
        await world.apply(bot, job)
        assert set(await world.cards()) == {first.id, second.id}
        posted = [c.kwargs["chat_id"] for c in bot.send_message.await_args_list]
        assert posted.count(-1001) == 1


async def test_a_new_picture_reaches_the_card(world, db_session):
    async with db_session() as session:
        await world.start(session)
        chat = await world.group(-1001)
        bot = fake_bot()
        world.event.poster_file_id = "old"
        await world.sync(bot)
        shown = (await world.cards())[chat.id]
        world.event.poster_file_id = "new"
        await world.sync(bot, "edited")
        media = bot.edit_message_media.await_args.kwargs["media"]
        assert media.media == "new"
        assert "Robotics Night" in media.caption
        assert (await world.cards())[chat.id] == shown


async def test_a_card_left_by_a_dropped_connection_is_removed_later(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.group(-1001)
        bot = fake_bot()
        await world.sync(bot)
        world.event.status = EventStatus.CANCELLED.value
        await session.flush()
        bot.delete_message.side_effect = DROPPED
        with pytest.raises(event_sync.EventSyncDeliveryError):
            await world.sync(bot, "cancelled")
        assert await world.cards() == {}

        # approved again before the retry, the new card has to stay
        world.event.status = EventStatus.APPROVED.value
        await session.flush()
        await world.sync(bot)
        job = await session.scalar(
            select(EventSyncJob).where(EventSyncJob.operation == "cancelled")
        )
        bot.delete_message.side_effect = None
        await world.apply(bot, job)
        assert bot.delete_message.await_args.kwargs["message_id"] == 100
        assert list((await world.cards()).values()) == [101]


async def test_a_failed_job_waits_and_lets_others_go_first(world, db_session):
    async with db_session() as session:
        await world.start(session)
        failed = EventSyncJob(event_id=world.event.id, operation="approved", attempts=1)
        other = EventSyncJob(event_id=world.event.id, operation="edited")
        session.add(failed)
        await session.flush()
        session.add(other)
        await event_sync._mark_job_failed(session, failed, RuntimeError("down"))
        assert (await _claim_next_job(session)).id == other.id
        assert await _claim_next_job(session) is None
        failed.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.flush()
        assert (await _claim_next_job(session)).id == failed.id


async def test_an_unchanged_list_is_left_alone(world, db_session):
    async with db_session() as session:
        await world.start(session)
        chat = await world.group(-1001)
        bot = fake_bot()
        chat.permissions_status = {"can_pin_messages": True}

        async def refresh():
            return await create_or_update_dashboard_message(
                session, bot, chat, only_changes=True
            )

        shown = await refresh()
        await refresh()
        assert bot.send_rich_message.await_count == 1
        assert bot.pin_chat_message.await_count == 1

        shown.last_rendered_at -= timedelta(hours=2)
        await refresh()
        world.event.title = "Another night"
        await session.flush()
        await refresh()
        assert bot.send_rich_message.await_count == 1
        assert bot.edit_message_text.await_count == 2
        assert bot.pin_chat_message.await_count == 1


async def test_changed_categories_bring_and_take_cards(world, db_session):
    async with db_session() as session:
        await world.start(session)
        chat, other = await world.group(-1), await world.group(-2)
        setting = await session.scalar(
            select(ChatCategorySetting).where(ChatCategorySetting.chat_id == chat.id)
        )
        setting.is_enabled = False
        bot = fake_bot()

        async def follow():
            await event_sync.sync_chat_cards(session, chat.id, {world.category.id})
            job = await session.scalar(
                select(EventSyncJob).order_by(EventSyncJob.id.desc()).limit(1)
            )
            await world.apply(bot, job)
            return set(await world.cards())

        await world.sync(bot)
        assert set(await world.cards()) == {other.id}
        setting.is_enabled = True
        await session.flush()
        assert await follow() == {chat.id, other.id}
        # the other group is not touched
        bot.edit_message_text.assert_not_awaited()
        setting.is_enabled = False
        await session.flush()
        assert await follow() == {other.id}


async def test_old_jobs_are_forgotten_but_the_newest_stays(world, db_session):
    async with db_session() as session:
        await world.start(session)
        old = datetime.now(UTC) - event_sync.KEEP_JOBS - timedelta(days=1)
        for status in ("completed", "failed", "pending", "completed"):
            session.add(
                EventSyncJob(
                    event_id=1, operation="approved", status=status, updated_at=old
                )
            )
            await session.flush()
        await event_sync.forget_old_jobs(session)
        left = await session.scalars(
            select(EventSyncJob.status).order_by(EventSyncJob.id)
        )
        assert list(left) == ["pending", "completed"]


async def test_someone_who_blocked_the_bot_is_reminded_by_numer(world, db_session):
    async with db_session() as session:
        await world.start(session)
        world.user.reminders_from = "telegram"
        await start_going(session, world.user, world.event)
        due = await session.scalar(select(Reminder).order_by(Reminder.id).limit(1))
        due.user, due.event = world.user, world.event
        bot = fake_bot()
        bot.send_message.side_effect = TelegramForbiddenError(
            method=None, message="bot was blocked by the user"
        )
        await deliver_reminder(bot, session, due, datetime.now(UTC))
        assert world.user.reminders_from == "numer"
        assert (await session.scalars(select(Reminder))).all() == []


async def test_one_event_reaches_every_group_of_this_bot(world, db_session):
    async with db_session() as session:
        await world.start(session)
        groups = [await world.group(-1000 - number, bot_id=1) for number in range(12)]
        old = await world.group(-2000, bot_id=2)
        bot = fake_bot()

        await world.sync(bot)

        sent_to = {call.kwargs["chat_id"] for call in bot.send_message.await_args_list}
        assert sent_to == {chat.telegram_chat_id for chat in groups}
        cards = await world.cards()
        assert set(cards) == {chat.id for chat in groups}
        assert old.id not in cards

        await world.sync(bot, operation="edited")
        assert bot.send_message.await_count == len(groups)
        assert bot.edit_message_text.await_count == len(groups)


async def test_one_failing_group_does_not_keep_the_card_from_the_others(
    world, db_session
):
    async with db_session() as session:
        await world.start(session)
        groups = [await world.group(-1000 - number) for number in range(4)]
        bot = fake_bot()
        ids = iter(range(100, 200))

        async def sent(*_args, **kwargs):
            if kwargs["chat_id"] == -1001:
                raise DROPPED
            return SimpleNamespace(message_id=next(ids))

        bot.send_message.side_effect = sent

        with pytest.raises(event_sync.EventSyncDeliveryError):
            await world.sync(bot)

        assert set(await world.cards()) == {
            chat.id for chat in groups if chat.telegram_chat_id != -1001
        }


async def test_the_sweep_leaves_groups_of_an_earlier_bot_alone(world, db_session):
    async with db_session() as session:
        await world.start(session)
        own = await world.group(-1001, bot_id=1)
        await world.group(-1002, bot_id=2)

        assert await get_all_active_dashboard_chat_ids(session, 1) == {own.id}


async def test_a_group_that_forbids_writing_is_passed(world, db_session):
    async with db_session() as session:
        await world.start(session)
        groups = [await world.group(-1000 - number) for number in range(3)]
        bot = fake_bot()
        ids = iter(range(100, 200))

        async def sent(*_args, **kwargs):
            if kwargs["chat_id"] == -1001:
                raise TelegramBadRequest(
                    method=None, message="not enough rights to send text messages"
                )
            return SimpleNamespace(message_id=next(ids))

        bot.send_message.side_effect = sent
        await world.sync(bot)

        assert set(await world.cards()) == {groups[0].id, groups[2].id}


async def test_a_card_too_old_to_delete_says_the_event_is_off(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.group(-1001)
        bot = fake_bot()
        await world.sync(bot)
        bot.delete_message.side_effect = TelegramBadRequest(
            method=None, message="message can't be deleted for everyone"
        )
        bot.edit_message_caption.side_effect = TelegramBadRequest(
            method=None, message="there is no caption in the message to edit"
        )

        await world.sync(bot, operation="cancelled")

        assert "cancelled" in bot.edit_message_text.await_args.kwargs["text"]
        assert await world.cards() == {}


async def test_an_archived_card_too_old_to_delete_stays(world, db_session):
    async with db_session() as session:
        await world.start(session)
        await world.group(-1001)
        bot = fake_bot()
        await world.sync(bot)
        bot.delete_message.side_effect = TelegramBadRequest(
            method=None, message="message can't be deleted for everyone"
        )

        await world.sync(bot, operation="archived")

        bot.edit_message_caption.assert_not_awaited()
        assert await world.cards() == {}
