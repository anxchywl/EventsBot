from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from sqlalchemy import delete, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import EventStatus
from app.models.event import Event
from app.models.event_notice import EventNotice
from app.models.favorite import Favorite
from app.models.reminder import Reminder
from app.models.user import User
from app.services.reminders import GOING_REMINDER, event_start

FROM_NUMER = "numer"
FROM_TELEGRAM = "telegram"
MOVED = "moved"
CANCELLED = "cancelled"
HISTORY = timedelta(days=365)
MAX_GOING = 500

# the same times numer uses, an hour before, the evening before and that morning
LEAD = timedelta(hours=1)
EVENING = time(18)
MORNING = time(9)
MORNING_GAP = timedelta(hours=2)


def going_times(start: datetime) -> list[datetime]:
    zone = start.tzinfo
    before = start.date() - timedelta(days=1)
    morning = datetime.combine(start.date(), MORNING, tzinfo=zone)
    times = [start - LEAD, datetime.combine(before, EVENING, tzinfo=zone)]
    if start - morning >= MORNING_GAP:
        times.append(morning)
    return times


async def _remind(session: AsyncSession, event: Event, user_ids: list[int]) -> None:
    start = event_start(event)
    now = datetime.now(UTC)
    rows = [
        {
            "user_id": user_id,
            "event_id": event.id,
            "remind_at": at.astimezone(UTC),
            "offset_minutes": int((start - at).total_seconds() // 60),
            "reminder_type": GOING_REMINDER,
        }
        for user_id in user_ids
        for at in going_times(start)
        if at > now
    ]
    if rows:
        # one the person set for the same time stays theirs
        await session.execute(insert(Reminder).values(rows).on_conflict_do_nothing())


# after the event moved, those already sent for a time that still holds stay sent
async def follow_event(session: AsyncSession, event: Event) -> None:
    start = event_start(event)
    kept = [
        (int((start - at).total_seconds() // 60), at.astimezone(UTC))
        for at in going_times(start)
    ]
    await session.execute(
        delete(Reminder).where(
            Reminder.event_id == event.id,
            Reminder.reminder_type == GOING_REMINDER,
            tuple_(Reminder.offset_minutes, Reminder.remind_at).not_in(kept),
        )
    )
    listeners = await session.scalars(
        select(User.id)
        .join(Favorite, Favorite.user_id == User.id)
        .where(Favorite.event_id == event.id, User.reminders_from == FROM_TELEGRAM)
    )
    await _remind(session, event, list(listeners))


async def start_going(session: AsyncSession, user: User, event: Event) -> bool:
    added = await session.scalar(
        insert(Favorite)
        .values(user_id=user.id, event_id=event.id)
        .on_conflict_do_nothing()
        .returning(Favorite.id)
    )
    if added is None:
        return False
    if user.reminders_from == FROM_TELEGRAM:
        await _remind(session, event, [user.id])
    return True


async def stop_going(session: AsyncSession, user: User, event_id: int) -> bool:
    removed = await session.scalar(
        delete(Favorite)
        .where(Favorite.user_id == user.id, Favorite.event_id == event_id)
        .returning(Favorite.id)
    )
    if removed is None:
        return False
    await session.execute(
        delete(Reminder).where(
            Reminder.user_id == user.id,
            Reminder.event_id == event_id,
            Reminder.reminder_type == GOING_REMINDER,
        )
    )
    await session.execute(
        delete(EventNotice).where(
            EventNotice.user_id == user.id, EventNotice.event_id == event_id
        )
    )
    return True


async def going_ids(session: AsyncSession, user: User) -> list[int]:
    ids = await session.scalars(
        select(Favorite.event_id)
        .where(Favorite.user_id == user.id)
        .order_by(Favorite.id.desc())
        .limit(MAX_GOING)
    )
    return list(ids)


# those the phone can show, events that were taken down are left out
async def going_events(session: AsyncSession, user: User) -> list[Event]:
    events = await session.scalars(
        select(Event)
        .join(Favorite, Favorite.event_id == Event.id)
        .where(
            Favorite.user_id == user.id,
            Event.status == EventStatus.APPROVED.value,
            Event.event_date >= (datetime.now(UTC) - HISTORY).date(),
        )
        .options(selectinload(Event.category))
        .order_by(Favorite.id.desc())
        .limit(MAX_GOING)
    )
    return list(events)


async def choose_reminders(session: AsyncSession, user: User, channel: str) -> None:
    if user.reminders_from == channel:
        return
    user.reminders_from = channel
    await session.flush()
    await session.execute(
        delete(Reminder).where(
            Reminder.user_id == user.id, Reminder.reminder_type == GOING_REMINDER
        )
    )
    await remind_of_going(session, user)


async def remind_of_going(session: AsyncSession, user: User) -> None:
    if user.reminders_from != FROM_TELEGRAM:
        return
    for event in await going_events(session, user):
        await _remind(session, event, [user.id])


# the phone learns of a change only when events opens, telegram can say it at once
async def announce(session: AsyncSession, event: Event, kind: str) -> None:
    if event_start(event) <= datetime.now(UTC):
        return
    people = await session.scalars(
        select(User.id)
        .join(Favorite, Favorite.user_id == User.id)
        .where(
            Favorite.event_id == event.id,
            User.telegram_id > 0,
            User.id != event.creator_user_id,
        )
    )
    rows = [
        {"user_id": user_id, "event_id": event.id, "kind": kind} for user_id in people
    ]
    if not rows:
        return
    fresh = {"kind": kind, "attempts": 0, "next_attempt_at": None}
    await session.execute(
        insert(EventNotice)
        .values(rows)
        .on_conflict_do_update(index_elements=["user_id", "event_id"], set_=fresh)
    )
