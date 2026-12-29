from __future__ import annotations

from functools import lru_cache
from html import escape
from pathlib import Path
from string import Template

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse

from app.localization import t, telegram_language
from app.services.accounts.telegram_account_links import CODE_PATTERN
from app.services.accounts.telegram_links import build_add_to_group_link
from app.web.auth import get_real_ip
from app.web.limiter import check_rate_limit
from app.web.schemas import AddToGroupLinkResponse
from app.web.telegram import get_bot_username

router = APIRouter(tags=["telegram-group"])

_TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "templates" / "add_to_group.html"
PAGE_LANGUAGES = (("en", "English"), ("ru", "Русский"), ("kk", "Қазақша"))
PAGE_KEYS = (
    "title",
    "intro",
    "does_title",
    "does_notify",
    "does_dashboard",
    "does_settings",
    "sees_title",
    "sees_commands",
    "sees_messages",
    "sees_profile",
    "rights_title",
    "rights_delete",
    "rights_pin",
    "rights_nothing_else",
    "remove_title",
    "remove_body",
    "languages",
    "does_groups",
)


@lru_cache(maxsize=1)
def _template() -> Template:
    return Template(_TEMPLATE_PATH.read_text(encoding="utf-8"))


async def _add_to_group_link() -> str | None:
    return build_add_to_group_link(bot_username=await get_bot_username())


def page_language(query: str | None, accept_language: str | None) -> str:
    if query:
        return telegram_language(query)
    for part in (accept_language or "").split(","):
        code = part.split(";")[0].strip()
        if code:
            return telegram_language(code)
    return "en"


def render_add_to_group_page(language: str, link: str | None) -> str:
    values = {
        key: escape(t(f"page.{key.replace('_', '.', 1)}", language))
        for key in PAGE_KEYS
    }
    if link:
        values["action"] = (
            f'<a class="action" href="{escape(link)}" rel="noopener">'
            f"{escape(t('page.button', language))}</a>"
        )
    else:
        values["action"] = (
            f'<p class="action">{escape(t("page.unavailable", language))}</p>'
        )
    current = "kk" if language == "kz" else language
    values["language_links"] = "".join(
        _language_link(code, label, code == current) for code, label in PAGE_LANGUAGES
    )
    values["html_lang"] = current
    return _template().substitute(values)


def _language_link(code: str, label: str, is_current: bool) -> str:
    marker = ' aria-current="page"' if is_current else ""
    return f'<a href="?lang={code}"{marker}>{label}</a>'


@router.get("/api/telegram/add-to-group", response_model=AddToGroupLinkResponse)
async def add_to_group_link() -> AddToGroupLinkResponse:
    link = await _add_to_group_link()
    if link is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Telegram unavailable")
    return AddToGroupLinkResponse(url=link)


@router.get("/add-to-group", response_class=HTMLResponse)
async def add_to_group_page(request: Request, lang: str | None = None) -> HTMLResponse:
    # the api middleware limits only /api/ paths
    await check_rate_limit(f"rate:ip:{get_real_ip(request)}:add-to-group", 30, 60)
    language = page_language(lang, request.headers.get("accept-language"))
    return HTMLResponse(
        render_add_to_group_page(language, await _add_to_group_link()),
        headers={"Cache-Control": "no-cache"},
    )


@lru_cache(maxsize=1)
def _numer_template() -> Template:
    return Template(_TEMPLATE_PATH.with_name("numer.html").read_text(encoding="utf-8"))


@router.get("/numer/{code}", response_class=HTMLResponse)
async def numer_page(code: str) -> HTMLResponse:
    if not CODE_PATTERN.fullmatch(code):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid link")
    return HTMLResponse(_numer_template().substitute(code=code))
