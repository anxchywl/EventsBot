import asyncio
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType
from aiogram.exceptions import (
    TelegramNetworkError,
)
from aiogram.utils.token import TokenValidationError
from fastapi import HTTPException

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-at-least-32-bytes")

from app.handlers import admin_chat  # noqa: E402
from app.web import telegram as web_telegram  # noqa: E402
from app.localization import t, telegram_language  # noqa: E402
from app.services.accounts.telegram_links import build_add_to_group_link  # noqa: E402
from app.web.routers import telegram_group  # noqa: E402

GROUP_ID = -4001


def _run(coro):
    return asyncio.run(coro)


def _chat(**kw):
    values = {
        "id": 7,
        "telegram_chat_id": GROUP_ID,
        "chat_type": "group",
        "setup_message_id": None,
        "categories_selected": False,
        "permissions_status": None,
    }
    values.update(kw)
    return SimpleNamespace(**values)


def _session():
    return SimpleNamespace(commit=AsyncMock())


class LinkTest(unittest.TestCase):
    def test_link_asks_for_no_rights(self):
        self.assertEqual(
            build_add_to_group_link(bot_username="@events_test_bot"),
            "https://t.me/events_test_bot?startgroup=setup",
        )

    def test_link_needs_a_username(self):
        self.assertIsNone(build_add_to_group_link(bot_username=None))

    def test_telegram_language_codes_map_to_catalogs(self):
        self.assertEqual(telegram_language("kk"), "kz")
        self.assertEqual(telegram_language("ru-RU"), "ru")
        self.assertEqual(telegram_language("de"), "en")
        self.assertEqual(telegram_language(None), "en")

    def test_catalogs_share_keys_and_follow_copy_rules(self):
        locales = Path(__file__).resolve().parents[3] / "backend" / "locales"
        catalogs = {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in locales.glob("*.json")
        }
        self.assertEqual(set(catalogs), {"en", "ru", "kz"})
        self.assertEqual(set(catalogs["ru"]), set(catalogs["en"]))
        self.assertEqual(set(catalogs["kz"]), set(catalogs["en"]))
        for catalog in catalogs.values():
            for value in catalog.values():
                for banned in ("—", "–", "·", "•", "!"):
                    self.assertNotIn(banned, value)


class AddToGroupPageTest(unittest.TestCase):
    def test_page_language_prefers_the_query(self):
        self.assertEqual(telegram_group.page_language("kk", "ru"), "kz")
        self.assertEqual(telegram_group.page_language(None, "ru-RU,en;q=0.5"), "ru")
        self.assertEqual(telegram_group.page_language(None, None), "en")

    def test_page_explains_privacy_rights_and_removal(self):
        link = build_add_to_group_link(bot_username="events_test_bot")
        page = telegram_group.render_add_to_group_page("en", link)
        for key in ("page.sees.messages", "page.rights.none", "page.remove.body"):
            self.assertIn(t(key, "en"), page.replace("&#x27;", "'"))
        self.assertIn('href="https://t.me/events_test_bot?startgroup=setup"', page)
        self.assertIn('<html lang="en">', page)

    def test_page_without_a_bot_says_telegram_is_unavailable(self):
        page = telegram_group.render_add_to_group_page("ru", None)
        self.assertIn(t("page.unavailable", "ru"), page)
        self.assertNotIn("t.me", page)

    def test_page_is_rate_limited_per_address(self):
        limit = AsyncMock()
        request = SimpleNamespace(
            client=SimpleNamespace(host="203.0.113.9"), headers={}
        )
        with (
            patch.object(telegram_group, "check_rate_limit", limit),
            patch.object(
                telegram_group, "get_bot_username", AsyncMock(return_value=None)
            ),
        ):
            _run(telegram_group.add_to_group_page(request, lang="ru"))
        self.assertEqual(limit.await_args.args[0], "rate:ip:203.0.113.9:add-to-group")

    def test_link_endpoint_returns_the_deep_link(self):
        with patch.object(
            telegram_group,
            "get_bot_username",
            AsyncMock(return_value="events_test_bot"),
        ):
            response = _run(telegram_group.add_to_group_link())
        self.assertIn("startgroup=setup", response.url)

    def test_link_endpoint_without_a_bot_is_unavailable(self):
        with patch.object(
            telegram_group, "get_bot_username", AsyncMock(return_value=None)
        ):
            with self.assertRaises(HTTPException) as ctx:
                _run(telegram_group.add_to_group_link())
        self.assertEqual(ctx.exception.status_code, 503)


class BotUsernameCacheTest(unittest.TestCase):
    def setUp(self):
        web_telegram._bot_username = None
        web_telegram._username_retry_at = 0.0
        self.addCleanup(setattr, web_telegram, "_bot_username", None)
        self.addCleanup(setattr, web_telegram, "_username_retry_at", 0.0)

    def test_a_failed_lookup_is_not_retried_at_once(self):
        get_me = AsyncMock(
            side_effect=TelegramNetworkError(method=SimpleNamespace(), message="down")
        )
        with patch.object(
            web_telegram, "get_web_bot", return_value=SimpleNamespace(get_me=get_me)
        ):
            self.assertIsNone(_run(web_telegram.get_bot_username()))
            self.assertIsNone(_run(web_telegram.get_bot_username()))
        get_me.assert_awaited_once()

    def test_a_bad_token_reads_as_unavailable(self):
        with patch.object(
            web_telegram, "get_web_bot", side_effect=TokenValidationError("bad")
        ):
            self.assertIsNone(_run(web_telegram.get_bot_username()))

    def test_a_found_username_is_kept(self):
        get_me = AsyncMock(return_value=SimpleNamespace(username="events_test_bot"))
        with patch.object(
            web_telegram, "get_web_bot", return_value=SimpleNamespace(get_me=get_me)
        ):
            _run(web_telegram.get_bot_username())
            self.assertEqual(_run(web_telegram.get_bot_username()), "events_test_bot")
        get_me.assert_awaited_once()


class BotRemovedTest(unittest.TestCase):
    def test_removal_waits_for_the_chat_lock(self):
        calls = []
        chat = _chat()

        async def lock(_session, chat_id):
            calls.append(("lock", chat_id))

        async def get(_session, chat_id):
            calls.append(("get", chat_id))
            return chat

        delete = AsyncMock()
        update = SimpleNamespace(
            chat=SimpleNamespace(id=GROUP_ID, type=ChatType.GROUP, title="Club")
        )
        session = _session()
        with (
            patch.object(admin_chat, "lock_chat", lock),
            patch.object(admin_chat, "get_chat_by_telegram_id", get),
            patch.object(admin_chat, "delete_chat_data", delete),
        ):
            _run(admin_chat.handle_bot_removed(update, session))
        self.assertEqual(calls, [("lock", GROUP_ID), ("get", GROUP_ID)])
        delete.assert_awaited_once_with(session, chat)
        session.commit.assert_awaited_once()
