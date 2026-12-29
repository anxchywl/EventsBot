from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.models.event import Event
from app.services.accounts.telegram_links import normalize_username

# telegram refuses a rich message above 500 blocks or 32768 characters
MAX_ROWS = 50
NEAR_DAYS = 7
CARD_PREFIX = "dv:"
SETTINGS_OPEN = "gs:open"

HEADING = "<h4>Upcoming events</h4>"
EMPTY = "<p>Nothing scheduled yet.</p>"


# one table for the coming week, so times line up under every day; later months
# stay folded and the list fits a phone
def render_dashboard(
    events: list[Event],
    *,
    bot_username: str | None,
    today: date | None = None,
    with_settings: bool = False,
) -> str:
    today = today or datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    buttons = _buttons(bot_username, with_settings)
    if not events:
        return f"{HEADING}{EMPTY}{buttons}"

    shown = events[:MAX_ROWS]
    last_near = today + timedelta(days=NEAR_DAYS - 1)
    near = [event for event in shown if event.event_date <= last_near]
    later = [event for event in shown if event.event_date > last_near]

    parts = [HEADING]
    if near:
        parts.append(_days_table(near, today))
    for index, (_, month) in enumerate(
        groupby(
            later, key=lambda event: (event.event_date.year, event.event_date.month)
        )
    ):
        month_events = list(month)
        # with an empty week the nearest month is what people came for
        opened = " open" if index == 0 and not near else ""
        parts.append(
            f"<details{opened}><summary><b>{_month_name(month_events[0].event_date, today)}</b>"
            f" · {len(month_events)}</summary>{_month_table(month_events)}</details>"
        )
    hidden = len(events) - len(shown)
    if hidden:
        parts.append(f"<p>{hidden} more in the app</p>")
    parts.append(buttons)
    return "".join(parts)


def _days_table(events: list[Event], today: date) -> str:
    rows = []
    for day, day_events in groupby(events, key=lambda event: event.event_date):
        rows.append(
            f'<tr><th colspan="2" align="left">{_day_name(day, today)}</th></tr>'
        )
        rows.extend(_row(event, _clock(event)) for event in day_events)
    return f"<table compact>{''.join(rows)}</table>"


def _month_table(events: list[Event]) -> str:
    rows = (
        _row(event, f"{event.event_date.day} {event.event_date:%b}<br>{_clock(event)}")
        for event in events
    )
    return f"<table compact>{''.join(rows)}</table>"


# a callback button wraps like text and opens no "Open this link?" question
def _row(event: Event, when: str) -> str:
    return (
        f'<tr><td valign="top"><b>{when}</b></td>'
        f'<td align="left"><tg-button type="callback_data" style="link" '
        f'data="{CARD_PREFIX}{html.escape(event.public_token, quote=True)}">'
        f"{html.escape(event.title)}</tg-button><br>{html.escape(event.location)}</td></tr>"
    )


def _clock(event: Event) -> str:
    return event.event_time.strftime("%H:%M")


def _day_name(day: date, today: date) -> str:
    if day == today:
        return "Today"
    if day == today + timedelta(days=1):
        return "Tomorrow"
    return f"{day:%A}, {day.day} {day:%B}"


def _month_name(day: date, today: date) -> str:
    return f"{day:%B}" if day.year == today.year else f"{day:%B %Y}"


def _buttons(bot_username: str | None, with_settings: bool) -> str:
    buttons = _all_events_button(bot_username)
    if with_settings:
        buttons += f'<tg-button type="callback_data" data="{SETTINGS_OPEN}">Settings</tg-button>'
    return f"<tg-button-row>{buttons}</tg-button-row>" if buttons else ""


def _all_events_button(bot_username: str | None) -> str:
    settings = get_settings()
    username = normalize_username(bot_username)
    short_name = normalize_username(settings.telegram_miniapp_short_name)
    if username and short_name:
        url = f"https://t.me/{username}/{short_name}"
    elif (settings.miniapp_base_url or "").startswith("https://"):
        url = settings.miniapp_base_url
    else:
        return ""
    return (
        f'<tg-button type="url" style="primary" '
        f'url="{html.escape(url, quote=True)}">All events</tg-button>'
    )
