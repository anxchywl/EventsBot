import os
from datetime import date, time
from unittest.mock import AsyncMock, patch

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")

import app.web.routers.flutter_events as fe  # noqa: E402
from app.models.enums import EventStatus  # noqa: E402
from app.models.event import Event  # noqa: E402
from app.services.catalog.events import apply_moderation_transition  # noqa: E402
from app.web.errors import ApiError  # noqa: E402
from app.web.schemas import (  # noqa: E402
    FlutterEventResubmit,
    FlutterEventStatusUpdate,
)

pytestmark = pytest.mark.anyio

FORM_FIELDS = (
    "title",
    "description",
    "event_date",
    "location",
    "category_id",
    "organizer_name",
    "it_equipment",
    "materials",
    "registration_url",
)


# the app sends every field of its form, filled from the event it showed
def form(shown: Event, *, base: bool = False, **changes) -> FlutterEventResubmit:
    return FlutterEventResubmit(
        **{
            **{name: getattr(shown, name) for name in FORM_FIELDS},
            "event_time": shown.event_time.strftime("%H:%M"),
            "event_end_time": shown.event_end_time.strftime("%H:%M"),
            **({"base_event_id": shown.id} if base else {}),
            **changes,
        }
    )


@pytest.fixture
def edited(db_session, make_user, make_category, make_event):
    class Edited:
        async def start(self, session):
            self.session = session
            self.user = await make_user(session)
            self.category = await make_category(session)
            self.parent = await make_event(
                session,
                self.user,
                self.category,
                status=EventStatus.APPROVED.value,
            )
            self.parent.poster_file_id = "published-cover"
            await session.flush()

        async def send(self, event, payload) -> Event:
            with (
                patch.object(fe, "check_rate_limit", AsyncMock()),
                patch.object(fe, "_delete_orphaned_covers", AsyncMock()) as deleted,
            ):
                item = await fe.resubmit_event(
                    event.id, payload, self.user, self.session
                )
            self.deleted_covers = deleted.await_args.args[0]
            return await self.session.get(Event, item.id)

    return Edited()


async def test_an_older_app_keeps_the_first_edit(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(
            edited.parent,
            form(edited.parent, title="New title", event_date=date(2099, 6, 1)),
        )
        first.poster_file_id = "new-cover"
        first.poster_storage_message_id = 77

        second = await edited.send(
            edited.parent, form(edited.parent, location="Main hall")
        )

        assert second.id != first.id
        assert second.location == "Main hall"
        assert second.title == "New title"
        assert second.event_date == date(2099, 6, 1)
        assert second.poster_file_id == "new-cover"
        assert second.poster_storage_message_id == 77
        assert edited.deleted_covers == []
        assert first.status == EventStatus.CANCELLED.value
        assert edited.parent.title == "Robotics Night"


async def test_a_second_edit_in_the_same_slot_is_no_conflict(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        second = await edited.send(
            edited.parent, form(first, base=True, description="Second")
        )
        assert (second.title, second.description) == ("First", "Second")


async def test_a_form_that_shows_the_first_edit_can_take_it_back(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(
            edited.parent, form(edited.parent, title="New title", materials="Paper")
        )
        second = await edited.send(
            edited.parent,
            form(first, base=True, title="Robotics Night", materials=None),
        )
        assert second.title == "Robotics Night"
        assert second.materials is None


async def test_new_line_breaks_are_a_change(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(
            edited.parent, form(edited.parent, description="One two")
        )
        second = await edited.send(
            edited.parent, form(first, base=True, description="One\ntwo")
        )
        assert second.description == "One\ntwo"


async def test_an_edit_sent_from_another_phone_meanwhile_is_kept(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        await edited.send(edited.parent, form(first, base=True, event_time="17:00"))
        third = await edited.send(
            edited.parent, form(first, base=True, location="Main hall")
        )
        assert third.title == "First"
        assert third.event_time == time(17, 0)
        assert third.location == "Main hall"


async def test_a_first_edit_approved_meanwhile_stays(db_session, edited, make_user):
    async with db_session() as session:
        await edited.start(session)
        admin = await make_user(session, telegram_id=2002, role="admin")
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        first.poster_file_id = "new-cover"
        await apply_moderation_transition(session, first, EventStatus.APPROVED, admin)
        second = await edited.send(
            edited.parent, form(first, base=True, location="Main hall")
        )
        assert second.title == "First"
        assert second.location == "Main hall"
        assert second.poster_file_id == "new-cover"


async def test_a_first_edit_refused_meanwhile_is_sent_again(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        first.poster_file_id = "new-cover"
        first.status = EventStatus.REJECTED.value
        await session.flush()
        second = await edited.send(
            edited.parent, form(first, base=True, location="Main hall")
        )
        assert second.title == "First"
        assert second.poster_file_id == "new-cover"
        assert first.status == EventStatus.REJECTED.value


async def test_a_first_edit_sent_back_meanwhile_is_replaced(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        first.status = EventStatus.NEEDS_CHANGES.value
        await session.flush()
        second = await edited.send(
            edited.parent, form(first, base=True, location="Main hall")
        )
        assert second.title == "First"
        assert first.status == EventStatus.CANCELLED.value


async def test_an_older_app_leaves_an_edit_sent_back_alone(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(
            edited.parent, form(edited.parent, event_date=date(2099, 6, 1))
        )
        first.status = EventStatus.NEEDS_CHANGES.value
        await session.flush()
        second = await edited.send(edited.parent, form(edited.parent, title="Other"))
        assert second.event_date == date(2099, 5, 1)
        assert first.status == EventStatus.NEEDS_CHANGES.value


async def test_an_edit_sent_back_is_corrected_in_the_slot_of_its_event(
    db_session, edited
):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        first.status = EventStatus.NEEDS_CHANGES.value
        await session.flush()
        corrected = await edited.send(first, form(first, title="Corrected"))
        assert corrected.id == first.id
        assert corrected.status == EventStatus.RESUBMITTED.value


async def test_a_corrected_edit_still_waits_and_is_kept(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        first.status = EventStatus.RESUBMITTED.value
        await session.flush()
        second = await edited.send(
            edited.parent, form(edited.parent, location="Main hall")
        )
        assert second.title == "First"
        assert first.status == EventStatus.CANCELLED.value


async def test_an_edit_of_another_event_is_no_base(db_session, edited, make_event):
    async with db_session() as session:
        await edited.start(session)
        other = await make_event(
            session, edited.user, edited.category, title="Chess", location="Library"
        )
        other.poster_file_id = "chess-cover"
        await session.flush()
        draft = await edited.send(
            edited.parent,
            form(edited.parent, title="First", base_event_id=other.id),
        )
        assert draft.title == "First"
        assert draft.poster_file_id == "published-cover"


async def test_a_draft_names_its_published_event(db_session, edited):
    async with db_session() as session:
        await edited.start(session)
        first = await edited.send(edited.parent, form(edited.parent, title="First"))
        mine = await fe.list_my_events(200, 0, edited.user, session)
        parents = {item.id: item.parent_event_id for item in mine}
        assert parents == {edited.parent.id: None, first.id: edited.parent.id}


async def test_a_request_nobody_answered_can_be_corrected(
    db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        user, category = await make_user(session), await make_category(session)
        event = await make_event(session, user, category)
        seen = fe.review_stamp(event)
        with patch.object(fe, "check_rate_limit", AsyncMock()):
            item = await fe.resubmit_event(
                event.id, form(event, title="Right title"), user, session
            )
        assert (item.id, item.title, item.status) == (
            event.id,
            "Right title",
            EventStatus.PENDING.value,
        )

        # a coordinator who still sees the old text decides nothing
        lock = AsyncMock(return_value=True)
        with (
            patch.object(fe, "_acquire_moderation_lock", lock),
            patch.object(fe, "_release_moderation_lock", AsyncMock()),
            pytest.raises(ApiError) as refused,
        ):
            await fe.moderate_event(
                event.id,
                FlutterEventStatusUpdate(status="approved", seen_version=seen),
                user,
                session,
            )
        assert (refused.value.status_code, refused.value.code) == (
            409,
            "changed_meanwhile",
        )
        assert event.status == EventStatus.PENDING.value
