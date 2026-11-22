import json

import pytest

from app.models.enums import EventStatus
from app.web.routers import flutter_events


async def _titles(session, **query):
    values = {"search": None, "category_slug": None, "limit": 200, "offset": 0}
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
