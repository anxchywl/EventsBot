from __future__ import annotations

import html
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.config import get_settings
from app.models.event import Event, EventCategory
from app.services.accounts.telegram_links import (
    build_event_deep_link,
    build_public_miniapp_event_url,
    build_telegram_miniapp_direct_link,
    build_telegram_text_share_link,
)

PHOTO_CAPTION_LIMIT = 1024


# trim escaped descriptions without splitting html entities
def escape_and_fit_description(
    raw_description: str, render_text, *, limit: int = PHOTO_CAPTION_LIMIT
) -> str:
    escaped_description = html.escape(raw_description or "")
    if len(render_text(escaped_description)) <= limit:
        return escaped_description

    suffix = "..."
    low = 0
    high = len(raw_description or "")
    best = suffix
    while low <= high:
        mid = (low + high) // 2
        candidate = html.escape((raw_description or "")[:mid]) + suffix
        if len(render_text(candidate)) <= limit:
            best = candidate
            low = mid + 1
        else:
            high = mid - 1
    return best


# render telegram-safe event card text
def format_event_card_text(event: Event, *, caption_safe: bool = False) -> str:
    title = html.escape(event.title)
    location = html.escape(event.location)
    organizer = html.escape(event.organizer_name)
    category = html.escape(event.category.name)
    date_text = event.event_date.strftime("%b %d, %Y")
    time_text = event.event_time.strftime("%H:%M")

    def render_text(description: str) -> str:
        return (
            f"<b>{title}</b>\n\n"
            f"{description}\n\n"
            f"<b>Date</b>: {date_text}\n"
            f"<b>Time</b>: {time_text}\n"
            f"<b>Location</b>: {location}\n"
            f"<b>Organizer</b>: {organizer}\n"
            f"<b>Category</b>: {category}"
        )

    description = (
        escape_and_fit_description(event.description, render_text)
        if caption_safe
        else html.escape(event.description)
    )
    return render_text(description)


# single button that opens the event in the telegram mini app
def build_event_page_keyboard(
    event: Event,
    *,
    bot_username: str | None = None,
    use_web_app: bool = False,
    open_event_only: bool = False,
    label: str = "Open in App",
) -> InlineKeyboardMarkup | None:
    settings = get_settings()
    # a url button (not web_app) so it also opens from group/channel posts, where
    # web_app buttons are not allowed
    url = (
        build_telegram_miniapp_direct_link(
            bot_username=bot_username,
            miniapp_short_name=settings.telegram_miniapp_short_name,
            public_token=event.public_token,
        )
        or build_public_miniapp_event_url(
            miniapp_base_url=settings.miniapp_base_url,
            public_token=event.public_token,
        )
        or build_event_deep_link(
            bot_username=bot_username,
            public_token=event.public_token,
        )
    )
    if not url:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=label, url=url)]]
    )


# prefer public links for shares so desktop clients avoid telegram's handoff page
def build_event_share_url(event: Event, *, bot_username: str | None) -> str | None:
    settings = get_settings()
    deep_link = (
        build_public_miniapp_event_url(
            miniapp_base_url=settings.miniapp_base_url,
            public_token=event.public_token,
        )
        or build_telegram_miniapp_direct_link(
            bot_username=bot_username,
            miniapp_short_name=settings.telegram_miniapp_short_name,
            public_token=event.public_token,
        )
        or build_event_deep_link(
            bot_username=bot_username,
            public_token=event.public_token,
        )
    )
    if not deep_link:
        return None

    return build_telegram_text_share_link(text=event.title, url=deep_link)


# resolve the best available deep link for an event
def build_event_link(event: Event, *, bot_username: str | None) -> str | None:
    settings = get_settings()
    return (
        build_telegram_miniapp_direct_link(
            bot_username=bot_username,
            miniapp_short_name=settings.telegram_miniapp_short_name,
            public_token=event.public_token,
        )
        or build_public_miniapp_event_url(
            miniapp_base_url=settings.miniapp_base_url,
            public_token=event.public_token,
        )
        or build_event_deep_link(
            bot_username=bot_username,
            public_token=event.public_token,
        )
    )


# render the event title as a link (or plain escaped text when no link is available)
def render_event_title_link(event: Event, *, bot_username: str | None) -> str:
    title = html.escape(event.title)
    event_link = build_event_link(event, bot_username=bot_username)
    if not event_link:
        return title
    return f'<a href="{html.escape(event_link, quote=True)}">{title}</a>'


def render_dashboard_event_line(
    event: Event,
    *,
    bot_username: str | None,
    include_date: bool,
) -> str:
    title_html = render_event_title_link(event, bot_username=bot_username)
    time_text = event.event_time.strftime("%H:%M")

    if include_date:
        date_text = event.event_date.strftime("%b %d")
        header = f"<b>{date_text} {time_text}</b>"
    else:
        header = f"<b>{time_text}</b>"

    # Return the date/time on one line and the title link on the next line for perfect mobile wrapping
    return f"{header}\n{title_html}"


# render a single event as a compact rich-message table row: "when" | "title"
def render_dashboard_event_row(
    event: Event,
    *,
    bot_username: str | None,
    date_style: str | None = None,
) -> str:
    title_html = render_event_title_link(event, bot_username=bot_username)
    time_text = event.event_time.strftime("%H:%M")

    # date_style controls the leading "when" cell: None -> time only,
    # "weekday" -> "Wed / time", "date" -> "Aug 05 / time"
    if date_style == "weekday":
        label = event.event_date.strftime("%a")
        when = f"<b>{label}</b><br>{time_text}"
    elif date_style == "date":
        label = event.event_date.strftime("%b %d")
        when = f"<b>{label}</b><br>{time_text}"
    else:
        when = f"<b>{time_text}</b>"

    return f"<tr><td>{when}</td><td>{title_html}</td></tr>"


# render owned events with management links
def render_private_events_list(
    events: list[Event],
    *,
    bot_username: str | None,
    categories: list[EventCategory] | None = None,
) -> str:
    if not events:
        return "<b>Events</b>\n\nNo approved upcoming events."

    lines = ["<b>Events</b>\n"]
    today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    for event in events:
        include_date = event.event_date != today
        lines.append(
            render_dashboard_event_line(
                event,
                bot_username=bot_username,
                include_date=include_date,
            )
        )

    if categories:
        category_names = ", ".join(category.name for category in categories)
        lines.append(f"\n<b>Categories</b>\n{html.escape(category_names)}")

    return "\n".join(lines)
