from datetime import date, time, timedelta
from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import AsyncMock, create_autospec, patch

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from app.handlers.dashboard_events import handle_dashboard_event, render_event_card
from app.services.telegram.dashboard_view import MAX_ROWS, render_dashboard

TODAY = date(2026, 12, 30)


def event(day=TODAY, title="Chess club", **fields):
    values = {
        "title": title,
        "event_date": day,
        "event_time": time(18, 0),
        "location": "Block 8",
        "public_token": "123e4567-e89b-12d3-a456-426614174000",
        "description": "Bring a board",
        "organizer_name": "Chess club",
        "poster_file_id": None,
    }
    return SimpleNamespace(**{**values, **fields})


def render(*events):
    return render_dashboard(list(events), bot_username="events_bot", today=TODAY)


class Balance(HTMLParser):
    def __init__(self):
        super().__init__()
        self.open = []

    def handle_starttag(self, tag, attrs):
        if tag not in {"br", "img"}:
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag


def test_the_week_is_one_table_with_a_heading_for_each_day():
    text = render(
        event(),
        event(TODAY + timedelta(days=1)),
        event(TODAY + timedelta(days=2)),
    )

    assert text.count("<table") == 1
    for heading in ("Today", "Tomorrow", "Friday, 1 January"):
        assert f">{heading}</th>" in text
    assert "Block 8" in text


def test_later_months_are_folded_until_the_week_is_empty():
    later = event(date(2027, 1, 20))

    assert "<details><summary><b>January 2027</b> · 1" in render(event(), later)
    assert "<details open>" in render(later)


def test_a_title_is_a_button_and_its_text_is_escaped():
    text = render(event(title="<Chess> & go"))

    assert 'data="dv:123e4567-e89b-12d3-a456-426614174000"' in text
    assert "&lt;Chess&gt; &amp; go" in text


def test_a_long_list_stays_within_the_limits_of_telegram():
    events = [
        event(TODAY + timedelta(days=number), title="Long " * 51, location="Hall " * 51)
        for number in range(MAX_ROWS + 25)
    ]

    text = render(*events)

    balance = Balance()
    balance.feed(text)
    assert not balance.open
    assert "25 more in the app" in text
    assert text.count('data="dv:') == MAX_ROWS
    assert MAX_ROWS * (255 + 255 + 40) < 32768


def test_an_empty_list_still_leads_to_the_app():
    text = render()

    assert "Nothing scheduled yet" in text
    assert "https://t.me/events_bot/events" in text


def test_the_card_shows_the_picture_and_folds_a_long_description():
    plain = render_event_card(event(), bot_username="events_bot", language="ru")
    assert plain.media is None
    assert "<blockquote>" in plain.html

    full = render_event_card(
        event(poster_file_id="file", description="word " * 100),
        bot_username="events_bot",
        language="ru",
    )
    assert full.media[0].media.media == "file"
    assert "<blockquote expandable>" in full.html


def press():
    return SimpleNamespace(
        id="77",
        data="dv:token",
        from_user=SimpleNamespace(language_code="ru"),
        message=SimpleNamespace(chat=SimpleNamespace(id=-100)),
        answer=AsyncMock(),
    )


@pytest.fixture
def found():
    path = "app.handlers.dashboard_events."
    with (
        patch(path + "get_available_event_by_public_token", AsyncMock()) as lookup,
        patch(path + "record_event_action", AsyncMock()),
    ):
        lookup.return_value = event()
        yield lookup


def bot(**fields):
    mock = create_autospec(Bot, instance=True, **fields)
    mock.me.return_value = SimpleNamespace(username="events_bot")
    return mock


@pytest.mark.anyio
async def test_a_press_shows_the_card_to_that_person_only(found):
    callback, sender = press(), bot()

    await handle_dashboard_event(callback, sender, AsyncMock())

    sent = sender.send_rich_message.await_args.kwargs
    assert sent["ephemeral_message_parameters"].callback_query_id == "77"
    callback.answer.assert_awaited_once_with()


@pytest.mark.anyio
async def test_a_picture_of_an_earlier_bot_is_left_out(found):
    found.return_value = event(poster_file_id="old")
    callback, sender = press(), bot()
    sender.send_rich_message.side_effect = [
        TelegramBadRequest(method=None, message="RICH_MESSAGE_PHOTO_INVALID"),
        None,
    ]

    await handle_dashboard_event(callback, sender, AsyncMock())

    assert sender.send_rich_message.await_args.kwargs["rich_message"].media is None
    callback.answer.assert_awaited_once_with()


@pytest.mark.anyio
async def test_an_app_without_such_cards_opens_the_bot(found):
    callback = press()
    sender = bot()
    sender.send_rich_message.side_effect = TelegramBadRequest(
        method=None, message="unsupported"
    )

    await handle_dashboard_event(callback, sender, AsyncMock())

    assert "start=event_" in callback.answer.await_args.kwargs["url"]


@pytest.mark.anyio
async def test_a_removed_event_is_said_in_the_language_of_the_reader(found):
    found.return_value = None
    callback = press()

    await handle_dashboard_event(callback, bot(), AsyncMock())

    assert callback.answer.await_args.args == ("Этого события больше нет.",)
