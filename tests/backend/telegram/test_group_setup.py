import asyncio
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.utils.token import TokenValidationError
from fastapi import HTTPException

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-at-least-32-bytes")

from app.handlers import admin_chat, categories, group_setup  # noqa: E402
from app.web import telegram as web_telegram  # noqa: E402
from app.localization import t, telegram_language  # noqa: E402
from app.services.accounts.telegram_links import build_add_to_group_link  # noqa: E402
from app.web.routers import telegram_group  # noqa: E402

GROUP_ID = -4001
READY = {
    "can_delete_messages": True,
    "can_pin_messages": True,
    "required_granted": True,
}
MISSING = {
    "can_delete_messages": False,
    "can_pin_messages": False,
    "required_granted": False,
}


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


def _bot():
    return SimpleNamespace(
        id=99,
        send_message=AsyncMock(return_value=SimpleNamespace(message_id=500)),
        edit_message_text=AsyncMock(),
        delete_message=AsyncMock(),
        get_chat_member=AsyncMock(),
    )


def _session():
    return SimpleNamespace(commit=AsyncMock())


def _buttons(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


def _member(status, **rights):
    return SimpleNamespace(status=status, **rights)


class LinkTest(unittest.TestCase):
    def test_link_asks_only_for_the_dashboard_rights(self):
        self.assertEqual(
            build_add_to_group_link(bot_username="@events_test_bot"),
            "https://t.me/events_test_bot"
            "?startgroup=setup&admin=delete_messages+pin_messages",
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


class SetupPanelTest(unittest.TestCase):
    def test_missing_rights_ask_for_delete_and_offer_a_recheck(self):
        chat = _chat(permissions_status=MISSING)
        text = group_setup.setup_text(chat, "en")
        self.assertIn(t("group.missing", "en"), text)
        self.assertIn("Delete messages: off", text)
        self.assertIn(t("group.privacy", "en"), text)
        self.assertEqual(
            _buttons(group_setup.setup_keyboard(chat, "en")),
            [group_setup.CHECK, group_setup.REMOVE],
        )

    def test_granted_rights_lead_to_categories(self):
        chat = _chat(permissions_status=READY)
        self.assertIn(t("group.next", "en"), group_setup.setup_text(chat, "en"))
        self.assertEqual(
            _buttons(group_setup.setup_keyboard(chat, "en")),
            [group_setup.CATEGORIES, group_setup.REMOVE],
        )

    def test_finished_setup_offers_the_dashboard(self):
        chat = _chat(permissions_status=READY, categories_selected=True)
        self.assertEqual(
            _buttons(group_setup.setup_keyboard(chat, "ru")),
            [group_setup.CATEGORIES, group_setup.DASHBOARD, group_setup.REMOVE],
        )
        self.assertIn(t("group.ready", "ru"), group_setup.setup_text(chat, "ru"))

    def test_panel_edits_its_message_in_place(self):
        bot = _bot()
        chat = _chat(permissions_status=READY, setup_message_id=41)
        _run(group_setup.show_setup_panel(bot, chat, "en"))
        bot.edit_message_text.assert_awaited_once()
        bot.send_message.assert_not_awaited()

    def test_panel_is_sent_again_when_its_message_is_gone(self):
        bot = _bot()
        bot.edit_message_text.side_effect = TelegramBadRequest(
            method=SimpleNamespace(), message="message to edit not found"
        )
        chat = _chat(permissions_status=READY, setup_message_id=41)
        _run(group_setup.show_setup_panel(bot, chat, "en"))
        bot.send_message.assert_awaited_once()
        self.assertEqual(chat.setup_message_id, 500)


class MembershipTest(unittest.TestCase):
    def setUp(self):
        self.chat = _chat()
        self.existing = None
        self.bot = _bot()
        self.session = _session()
        self.register = AsyncMock(return_value=self.chat)
        self.allowed = AsyncMock(return_value=True)
        for patcher in (
            patch.object(
                group_setup,
                "upsert_user_from_telegram",
                AsyncMock(return_value=SimpleNamespace(id=3)),
            ),
            patch.object(
                group_setup,
                "get_chat_by_telegram_id",
                AsyncMock(side_effect=lambda *_: self.existing),
            ),
            patch.object(group_setup, "register_chat", self.register),
            patch.object(group_setup, "sync_chat_telegram_metadata", AsyncMock()),
            patch.object(group_setup, "lock_chat", AsyncMock()),
            patch.object(group_setup, "check_bot_rate_limit", self.allowed),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _update(self, old, new, chat_type=ChatType.GROUP, language="en"):
        return SimpleNamespace(
            chat=SimpleNamespace(id=GROUP_ID, type=chat_type),
            from_user=SimpleNamespace(id=5, language_code=language),
            old_chat_member=_member(old),
            new_chat_member=new,
        )

    def test_added_without_rights_posts_the_welcome(self):
        update = self._update(
            ChatMemberStatus.LEFT, _member(ChatMemberStatus.MEMBER), language="kk"
        )
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn(t("group.missing", "kz"), text)
        self.assertEqual(self.chat.setup_message_id, 500)
        self.session.commit.assert_awaited()

    def test_added_as_admin_goes_straight_to_categories(self):
        new = _member(
            ChatMemberStatus.ADMINISTRATOR,
            can_delete_messages=True,
            can_pin_messages=True,
        )
        update = self._update(ChatMemberStatus.LEFT, new)
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        markup = self.bot.send_message.await_args.kwargs["reply_markup"]
        self.assertIn(group_setup.CATEGORIES, _buttons(markup))

    def test_re_added_group_starts_over(self):
        self.chat.categories_selected = True
        update = self._update(ChatMemberStatus.KICKED, _member(ChatMemberStatus.MEMBER))
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.bot.send_message.assert_awaited_once()

    def test_set_up_group_stays_quiet_when_rights_stay_enough(self):
        self.chat.categories_selected = True
        self.existing = self.chat
        new = _member(ChatMemberStatus.ADMINISTRATOR, can_delete_messages=True)
        update = self._update(ChatMemberStatus.ADMINISTRATOR, new)
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.bot.send_message.assert_not_awaited()
        self.bot.edit_message_text.assert_not_awaited()

    def test_set_up_group_hears_when_delete_is_taken_away(self):
        self.chat.categories_selected = True
        self.existing = self.chat
        update = self._update(
            ChatMemberStatus.ADMINISTRATOR, _member(ChatMemberStatus.MEMBER)
        )
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        markup = self.bot.send_message.await_args.kwargs["reply_markup"]
        self.assertIn(group_setup.CHECK, _buttons(markup))

    def test_migrated_supergroup_stays_quiet_on_its_first_update(self):
        self.chat.categories_selected = True
        self.existing = self.chat
        new = _member(ChatMemberStatus.ADMINISTRATOR, can_delete_messages=True)
        update = self._update(ChatMemberStatus.LEFT, new, ChatType.SUPERGROUP)
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.bot.send_message.assert_not_awaited()

    def test_channels_are_recorded_without_a_public_panel(self):
        new = _member(
            ChatMemberStatus.ADMINISTRATOR,
            can_delete_messages=True,
            can_pin_messages=True,
        )
        update = self._update(ChatMemberStatus.LEFT, new, ChatType.CHANNEL)
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.register.assert_awaited_once()
        self.assertFalse(self.chat.permissions_status["required_granted"])
        self.bot.send_message.assert_not_awaited()
        self.session.commit.assert_awaited()

    def test_a_group_that_blocks_the_bot_still_gets_registered(self):
        self.bot.send_message.side_effect = TelegramForbiddenError(
            method=SimpleNamespace(), message="bot can't send messages"
        )
        update = self._update(ChatMemberStatus.LEFT, _member(ChatMemberStatus.MEMBER))
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.session.commit.assert_awaited()
        self.assertIsNone(self.chat.setup_message_id)

    def test_a_telegram_timeout_keeps_the_registration(self):
        self.bot.send_message.side_effect = TelegramNetworkError(
            method=SimpleNamespace(), message="request timeout"
        )
        update = self._update(ChatMemberStatus.LEFT, _member(ChatMemberStatus.MEMBER))
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.session.commit.assert_awaited()

    def test_repeated_adds_stop_posting_panels(self):
        self.allowed.return_value = False
        update = self._update(ChatMemberStatus.LEFT, _member(ChatMemberStatus.MEMBER))
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.bot.send_message.assert_not_awaited()
        self.session.commit.assert_awaited()
        self.assertEqual(self.allowed.await_args.args[:2], (GROUP_ID, "group_panel"))

    def test_private_chats_are_ignored(self):
        update = self._update(
            ChatMemberStatus.LEFT, _member(ChatMemberStatus.MEMBER), ChatType.PRIVATE
        )
        _run(group_setup.handle_bot_present(update, self.bot, self.session))
        self.bot.send_message.assert_not_awaited()


class CallbackTest(unittest.TestCase):
    def setUp(self):
        self.chat = _chat(permissions_status=READY, setup_message_id=41)
        self.bot = _bot()
        self.session = _session()
        self.admin = AsyncMock(return_value=True)
        for patcher in (
            patch.object(group_setup, "check_admin_permission", self.admin),
            patch.object(
                group_setup,
                "get_chat_by_telegram_id",
                AsyncMock(return_value=self.chat),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _callback(self, data, language="en"):
        return SimpleNamespace(
            data=data,
            from_user=SimpleNamespace(id=5, language_code=language),
            message=SimpleNamespace(
                message_id=41, chat=SimpleNamespace(id=GROUP_ID, type=ChatType.GROUP)
            ),
            answer=AsyncMock(),
        )

    def test_members_cannot_change_settings(self):
        self.admin.return_value = False
        callback = self._callback(group_setup.CATEGORIES, language="ru")
        _run(group_setup.handle_choose_categories(callback, self.bot, self.session))
        callback.answer.assert_awaited_once_with(
            t("group.admins_only", "ru"), show_alert=True
        )
        self.bot.edit_message_text.assert_not_awaited()

    def test_categories_open_in_the_panel_message(self):
        callback = self._callback(group_setup.CATEGORIES)
        chooser = AsyncMock()
        with (
            patch.object(
                group_setup,
                "load_category_selection",
                AsyncMock(return_value=([], set())),
            ),
            patch.object(group_setup, "show_category_chooser_message", chooser),
        ):
            _run(group_setup.handle_choose_categories(callback, self.bot, self.session))
        self.assertEqual(chooser.await_args.kwargs["message_id"], 41)
        self.assertEqual(chooser.await_args.kwargs["language"], "en")

    def test_categories_wait_for_the_delete_right(self):
        self.chat.permissions_status = MISSING
        callback = self._callback(group_setup.CATEGORIES)
        _run(group_setup.handle_choose_categories(callback, self.bot, self.session))
        callback.answer.assert_awaited_once_with(
            t("group.needs_delete", "en"), show_alert=True
        )

    def test_check_again_reads_the_current_rights(self):
        self.chat.permissions_status = MISSING
        self.bot.get_chat_member.return_value = _member(
            ChatMemberStatus.ADMINISTRATOR, can_delete_messages=True
        )
        callback = self._callback(group_setup.CHECK)
        _run(group_setup.handle_check_rights(callback, self.bot, self.session))
        self.assertTrue(self.chat.permissions_status["required_granted"])
        markup = self.bot.edit_message_text.await_args.kwargs["reply_markup"]
        self.assertIn(group_setup.CATEGORIES, _buttons(markup))
        callback.answer.assert_awaited_once_with()

    def test_check_again_survives_a_telegram_failure(self):
        self.bot.get_chat_member.side_effect = TelegramRetryAfter(
            method=SimpleNamespace(), message="retry", retry_after=5
        )
        callback = self._callback(group_setup.CHECK)
        _run(group_setup.handle_check_rights(callback, self.bot, self.session))
        callback.answer.assert_awaited_once_with(
            t("group.check_failed", "en"), show_alert=True
        )
        self.session.commit.assert_not_awaited()

    def test_check_again_answers_when_telegram_is_down(self):
        self.bot.get_chat_member.side_effect = TelegramServerError(
            method=SimpleNamespace(), message="bad gateway"
        )
        callback = self._callback(group_setup.CHECK)
        _run(group_setup.handle_check_rights(callback, self.bot, self.session))
        callback.answer.assert_awaited_once_with(
            t("group.check_failed", "en"), show_alert=True
        )

    def test_recreate_dashboard_replaces_the_panel(self):
        self.chat.categories_selected = True
        dashboard = AsyncMock()
        callback = self._callback(group_setup.DASHBOARD)
        with patch.object(group_setup, "create_or_update_dashboard_message", dashboard):
            _run(
                group_setup.handle_recreate_dashboard(callback, self.bot, self.session)
            )
        dashboard.assert_awaited_once()
        self.bot.delete_message.assert_awaited_once_with(
            chat_id=GROUP_ID, message_id=41
        )
        self.assertIsNone(self.chat.setup_message_id)

    def test_anyone_can_read_how_to_remove(self):
        callback = self._callback(group_setup.REMOVE, language="kk")
        _run(group_setup.handle_how_to_remove(callback))
        callback.answer.assert_awaited_once_with(
            t("group.remove", "kz"), show_alert=True
        )
        self.admin.assert_not_awaited()


class SettingsCommandTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(group_setup, "lock_chat", AsyncMock())
        patcher.start()
        self.addCleanup(patcher.stop)

    def _message(self, sender_chat=None):
        return SimpleNamespace(
            message_id=60,
            chat=SimpleNamespace(id=GROUP_ID, type=ChatType.GROUP),
            from_user=SimpleNamespace(id=5, language_code="en"),
            sender_chat=sender_chat,
        )

    def test_anonymous_admins_get_the_panel(self):
        bot = _bot()
        chat = _chat(permissions_status=READY)
        upsert = AsyncMock()
        admin = AsyncMock(return_value=False)
        message = self._message(sender_chat=SimpleNamespace(id=GROUP_ID))
        message.from_user = SimpleNamespace(id=1087968824, language_code=None)
        with (
            patch.object(group_setup, "check_admin_permission", admin),
            patch.object(group_setup, "upsert_user_from_telegram", upsert),
            patch.object(
                group_setup, "get_chat_by_telegram_id", AsyncMock(return_value=chat)
            ),
            patch.object(group_setup, "sync_chat_telegram_metadata", AsyncMock()),
        ):
            _run(group_setup.handle_group_settings(message, bot, _session()))
        bot.send_message.assert_awaited_once()
        admin.assert_not_awaited()
        upsert.assert_not_awaited()

    def test_a_channel_posting_into_the_group_is_not_an_admin(self):
        bot = _bot()
        message = self._message(sender_chat=SimpleNamespace(id=-1009999))
        with patch.object(
            group_setup, "check_admin_permission", AsyncMock(return_value=False)
        ):
            _run(group_setup.handle_group_settings(message, bot, _session()))
        bot.send_message.assert_not_awaited()

    def test_the_deep_link_start_message_is_removed(self):
        bot = _bot()
        _run(group_setup.handle_group_start_link(self._message(), bot))
        bot.delete_message.assert_awaited_once_with(chat_id=GROUP_ID, message_id=60)

    def test_members_are_ignored(self):
        bot = _bot()
        with patch.object(
            group_setup, "check_admin_permission", AsyncMock(return_value=False)
        ):
            _run(group_setup.handle_group_settings(self._message(), bot, _session()))
        bot.send_message.assert_not_awaited()

    def test_admins_get_a_fresh_panel_and_the_old_one_goes(self):
        bot = _bot()
        chat = _chat(permissions_status=READY, setup_message_id=41)
        with (
            patch.object(
                group_setup, "check_admin_permission", AsyncMock(return_value=True)
            ),
            patch.object(
                group_setup,
                "upsert_user_from_telegram",
                AsyncMock(return_value=SimpleNamespace(id=3)),
            ),
            patch.object(
                group_setup, "get_chat_by_telegram_id", AsyncMock(return_value=chat)
            ),
            patch.object(group_setup, "sync_chat_telegram_metadata", AsyncMock()),
        ):
            _run(group_setup.handle_group_settings(self._message(), bot, _session()))
        bot.send_message.assert_awaited_once()
        self.assertEqual(chat.setup_message_id, 500)
        deleted = [
            call.kwargs["message_id"] for call in bot.delete_message.await_args_list
        ]
        self.assertEqual(deleted, [41, 60])


class MigrationTest(unittest.TestCase):
    def _message(self, **kw):
        return SimpleNamespace(
            chat=SimpleNamespace(id=-1001, type=ChatType.SUPERGROUP),
            from_user=SimpleNamespace(id=5, language_code="en"),
            **kw,
        )

    def test_old_group_moves_its_settings(self):
        migrate = AsyncMock(return_value=(_chat(), 77))
        message = SimpleNamespace(
            chat=SimpleNamespace(id=GROUP_ID), migrate_to_chat_id=-1001
        )
        bot = _bot()
        with patch.object(group_setup, "migrate_chat", migrate):
            _run(group_setup.handle_migrated_away(message, bot, _session()))
        self.assertEqual(migrate.await_args.args[1:], (GROUP_ID, -1001))
        bot.delete_message.assert_awaited_once_with(chat_id=-1001, message_id=77)

    def test_set_up_supergroup_gets_its_dashboard_back(self):
        bot = _bot()
        chat = _chat(
            telegram_chat_id=-1001, permissions_status=READY, categories_selected=True
        )
        dashboard = AsyncMock()
        with (
            patch.object(
                group_setup, "migrate_chat", AsyncMock(return_value=(chat, None))
            ),
            patch.object(group_setup, "sync_chat_telegram_metadata", AsyncMock()),
            patch.object(group_setup, "create_or_update_dashboard_message", dashboard),
        ):
            _run(
                group_setup.handle_migrated_here(
                    self._message(migrate_from_chat_id=GROUP_ID), bot, _session()
                )
            )
        dashboard.assert_awaited_once()
        self.assertEqual(
            bot.send_message.await_args.kwargs["text"], t("group.migrated", "en")
        )

    def test_unfinished_supergroup_gets_the_setup_panel(self):
        bot = _bot()
        chat = _chat(telegram_chat_id=-1001, permissions_status=READY)
        with (
            patch.object(
                group_setup, "migrate_chat", AsyncMock(return_value=(chat, None))
            ),
            patch.object(group_setup, "sync_chat_telegram_metadata", AsyncMock()),
        ):
            _run(
                group_setup.handle_migrated_here(
                    self._message(migrate_from_chat_id=GROUP_ID), bot, _session()
                )
            )
        markup = bot.send_message.await_args.kwargs["reply_markup"]
        self.assertIn(group_setup.CATEGORIES, _buttons(markup))

    def test_unknown_group_is_left_alone(self):
        bot = _bot()
        with patch.object(
            group_setup, "migrate_chat", AsyncMock(return_value=(None, None))
        ):
            _run(
                group_setup.handle_migrated_here(
                    self._message(migrate_from_chat_id=GROUP_ID), bot, _session()
                )
            )
        bot.send_message.assert_not_awaited()


class AddToGroupPageTest(unittest.TestCase):
    def test_page_language_prefers_the_query(self):
        self.assertEqual(telegram_group.page_language("kk", "ru"), "kz")
        self.assertEqual(telegram_group.page_language(None, "ru-RU,en;q=0.5"), "ru")
        self.assertEqual(telegram_group.page_language(None, None), "en")

    def test_page_explains_privacy_rights_and_removal(self):
        link = build_add_to_group_link(bot_username="events_test_bot")
        page = telegram_group.render_add_to_group_page("en", link)
        for key in ("page.sees.messages", "page.rights.delete", "page.remove.body"):
            self.assertIn(t(key, "en"), page.replace("&#x27;", "'"))
        self.assertIn('href="https://t.me/events_test_bot?startgroup=setup&amp;', page)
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


class RealAdminStatusTest(unittest.TestCase):
    # aiogram only unwraps a real CallbackQuery, so these use the message shape
    def _callback(self, status, chat_type=ChatType.SUPERGROUP):
        bot = SimpleNamespace(get_chat_member=AsyncMock(return_value=_member(status)))
        chat = SimpleNamespace(id=GROUP_ID, type=chat_type)
        event = SimpleNamespace(
            from_user=SimpleNamespace(id=5),
            chat=chat,
            message=SimpleNamespace(chat=chat),
        )
        return event, bot

    def _allowed(self, status, chat_type=ChatType.SUPERGROUP):
        callback, bot = self._callback(status, chat_type)
        with patch.object(
            categories, "get_settings", return_value=SimpleNamespace(admin_ids=[])
        ):
            return _run(categories.check_admin_permission(callback, bot))

    def test_administrators_and_creators_may_change_settings(self):
        self.assertTrue(self._allowed(ChatMemberStatus.ADMINISTRATOR))
        self.assertTrue(self._allowed(ChatMemberStatus.CREATOR))

    def test_members_and_restricted_users_may_not(self):
        self.assertFalse(self._allowed(ChatMemberStatus.MEMBER))
        self.assertFalse(self._allowed(ChatMemberStatus.RESTRICTED))

    def test_channel_admins_are_not_asked(self):
        self.assertFalse(
            self._allowed(ChatMemberStatus.ADMINISTRATOR, ChatType.CHANNEL)
        )

    def test_global_admins_may_change_any_group(self):
        callback, bot = self._callback(ChatMemberStatus.MEMBER)
        with patch.object(
            categories, "get_settings", return_value=SimpleNamespace(admin_ids=[5])
        ):
            self.assertTrue(_run(categories.check_admin_permission(callback, bot)))

    def test_member_tapping_a_panel_button_is_refused(self):
        callback, bot = self._callback(ChatMemberStatus.MEMBER)
        callback.data = group_setup.CATEGORIES
        callback.from_user = SimpleNamespace(id=5, language_code="en")
        callback.answer = AsyncMock()
        with patch.object(
            categories, "get_settings", return_value=SimpleNamespace(admin_ids=[])
        ):
            _run(group_setup.handle_choose_categories(callback, bot, _session()))
        callback.answer.assert_awaited_once_with(
            t("group.admins_only", "en"), show_alert=True
        )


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
