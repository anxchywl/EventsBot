import json
from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.analytics import EventAnalytics
from app.models.enums import EventStatus
from app.web.routers import flutter_events


async def _titles(session, **query):
    values = {
        "search": None,
        "category_slug": None,
        "limit": 200,
        "offset": 0,
        "period": None,
    }
    response = await flutter_events.list_events(
        **{**values, **query}, user=None, session=session
    )
    return [row["title"] for row in json.loads(response.body)]


@pytest.mark.anyio
async def test_the_list_is_built_once_until_an_event_changes(
    db_session, make_user, make_category, make_event, monkeypatch
):
    built = []
    build = flutter_events._approved_page

    async def counted(*args):
        built.append(args)
        return await build(*args)

    monkeypatch.setattr(flutter_events, "_approved_page", counted)
    approved = EventStatus.APPROVED.value
    async with db_session() as session:
        user, category = await make_user(session), await make_category(session)
        event = await make_event(
            session, user, category, title="First", status=approved
        )
        assert await _titles(session) == ["First"]
        assert await _titles(session) == ["First"]
        assert len(built) == 1

        # a savepoint gives the rows a new transaction id, as a commit would
        async with session.begin_nested():
            event.title = "Renamed"
        assert await _titles(session) == ["Renamed"]

        async with session.begin_nested():
            other = await make_event(
                session,
                user,
                category,
                title="Second",
                location="Block D",
                status=approved,
            )
        assert await _titles(session) == ["Renamed", "Second"]

        async with session.begin_nested():
            other.status = EventStatus.CANCELLED.value
        assert await _titles(session) == ["Renamed"]
        assert await _titles(session, category_slug="none") == []
        assert await _titles(session, search="ren") == ["Renamed"]


@pytest.mark.anyio
async def test_past_events_come_apart_and_the_latest_first(
    db_session, make_user, make_category, make_event
):
    today = datetime.now(UTC).date()
    async with db_session() as session:
        user, category = await make_user(session), await make_category(session)
        for title, days in (("Old", -9), ("Older", -10), ("Soon", 5), ("Later", 6)):
            await make_event(
                session,
                user,
                category,
                title=title,
                event_date=today + timedelta(days=days),
                status=EventStatus.APPROVED.value,
            )
        assert await _titles(session, period="upcoming") == ["Soon", "Later"]
        assert await _titles(session, period="past") == ["Old", "Older"]
        assert await _titles(session, period="past", limit=1) == ["Old"]
        # an older app asks for everything
        assert await _titles(session) == ["Older", "Old", "Soon", "Later"]


@pytest.mark.anyio
async def test_visits_and_registrations_from_numer_are_counted(
    db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        user, category = await make_user(session), await make_category(session)
        shown = await make_event(
            session, user, category, status=EventStatus.APPROVED.value
        )
        hidden = await make_event(
            session, user, category, event_date=date(2099, 6, 1), event_time=time(9)
        )
        with (
            patch.object(flutter_events, "is_new_open", AsyncMock(return_value=True)),
            patch.object(flutter_events, "schedule_analytics_changed"),
            patch.object(session, "commit", session.flush),
        ):
            for event in (shown, hidden):
                await flutter_events.count_open(event.id, user, session)
                await flutter_events.count_registration(event.id, user, session)
                await flutter_events.count_registration(event.id, user, session)
        rows = await session.execute(
            select(EventAnalytics.event_id, EventAnalytics.action).order_by(
                EventAnalytics.id
            )
        )
        assert rows.all() == [(shown.id, "open"), (shown.id, "register_click")]
