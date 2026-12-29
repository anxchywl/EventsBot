import asyncio
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.types import InaccessibleMessage
from sqlalchemy.exc import OperationalError

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-at-least-32-bytes")

from app.handlers import telegram_link  # noqa: E402
from app.localization import t  # noqa: E402
from app.services.accounts.telegram_account_links import (  # noqa: E402
    LINK_TTL_SECONDS,
    LinkOutcome,
    LinkPayload,
    LinkPreview,
    create_link_code,
    mask_email,
    peek_link,
    plain_name,
    take_link,
)

ISSUER = "https://securetoken.google.com/numer-test"


def _run(coro):
    return asyncio.run(coro)


class FakeRedis:
    def __init__(self):
        self.store = {}
        self.expiries = {}

    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.store:
            return None
        self.store[key] = value
        self.expiries[key] = ex
        return True

    async def get(self, key):
        return self.store.get(key)

    async def getdel(self, key):
        self.expiries.pop(key, None)
        return self.store.pop(key, None)

    async def delete(self, key):
        self.expiries.pop(key, None)
        self.store.pop(key, None)


def _create(redis, email="student@nu.edu.kz", name=None):
    return _run(
        create_link_code(redis, issuer=ISSUER, subject="uid-1", email=email, name=name)
    )


class LinkCodeTest(unittest.TestCase):
    def test_code_round_trips_once(self):
        redis = FakeRedis()
        code = _create(redis)
        expected = LinkPayload(
            issuer=ISSUER, subject="uid-1", email="student@nu.edu.kz"
        )

        self.assertEqual(_run(peek_link(redis, code)), expected)
        self.assertEqual(_run(peek_link(redis, code)), expected)
        self.assertEqual(_run(take_link(redis, code)), expected)
        self.assertIsNone(_run(take_link(redis, code)))
        self.assertIsNone(_run(peek_link(redis, code)))

    def test_code_expires_after_ten_minutes(self):
        redis = FakeRedis()
        code = _create(redis)
        self.assertEqual(LINK_TTL_SECONDS, 600)
        self.assertEqual(redis.expiries[f"telegram_link:{code}"], 600)

    def test_code_fits_a_telegram_start_parameter(self):
        code = _create(FakeRedis())
        start = f"link_{code}"
        self.assertLessEqual(len(start), 64)
        self.assertRegex(start, r"^[A-Za-z0-9_-]+$")
        self.assertLessEqual(len(f"tglink:y:{code}".encode()), 64)

    def test_payload_without_email_stores_null(self):
        redis = FakeRedis()
        code = _create(redis, email=None)
        stored = json.loads(redis.store[f"telegram_link:{code}"])
        self.assertIsNone(stored["email"])
        self.assertIsNone(_run(peek_link(redis, code)).email)

    def test_collision_retries_once_then_fails(self):
        redis = FakeRedis()
        redis.set = AsyncMock(side_effect=[None, True])
        self.assertTrue(_create(redis))
        self.assertEqual(redis.set.await_count, 2)
        self.assertTrue(redis.set.await_args.kwargs["nx"])

        redis.set = AsyncMock(return_value=None)
        with self.assertRaises(RuntimeError):
            _create(redis)

    def test_malformed_payload_is_none(self):
        redis = FakeRedis()
        for raw in ("not json", "[]", '{"issuer": 1, "subject": "s"}'):
            redis.store["telegram_link:bad"] = raw
            self.assertIsNone(_run(peek_link(redis, "bad")))
        redis.store["telegram_link:bad"] = '{"issuer": "i", "subject": "s"}'
        self.assertEqual(
            _run(take_link(redis, "bad")),
            LinkPayload(issuer="i", subject="s", email=None),
        )


class MaskEmailTest(unittest.TestCase):
    def test_masks_local_part(self):
        self.assertEqual(mask_email("ab@nu.edu.kz"), "a***@nu.edu.kz")
        self.assertEqual(mask_email("a@x.y"), "a***@x.y")

    def test_missing_email_is_none(self):
        self.assertIsNone(mask_email(None))
        self.assertIsNone(mask_email("no-at-sign"))


class PlainNameTest(unittest.TestCase):
    def test_keeps_names_and_drops_what_telegram_would_link(self):
        self.assertEqual(plain_name("  Aruzhan  O'Neil-Ким "), "Aruzhan O'Neil-Ким")
        self.assertEqual(plain_name("see t.me/evil @evil <b>"), "see tmeevil evil b")
        self.assertIsNone(plain_name("<<>>"))
        self.assertIsNone(plain_name(None))
        self.assertEqual(len(plain_name("a" * 300)), 64)


class BotStartTest(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.preview = AsyncMock(return_value=LinkPreview(None))
        for patcher in (
            patch.object(telegram_link, "get_redis", return_value=self.redis),
            patch.object(telegram_link, "preview_link", self.preview),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _start(self, args, language="en"):
        message = SimpleNamespace(
            answer=AsyncMock(), from_user=SimpleNamespace(id=5, language_code=language)
        )
        command = SimpleNamespace(args=args)
        _run(telegram_link.handle_link_start(message, command, object()))
        message.answer.assert_awaited_once()
        return message.answer.await_args

    def test_one_question_names_the_account_and_warns(self):
        code = _create(self.redis, email="aruzhan@nu.edu.kz", name="Aruzhan")
        answer = self._start(f"link_{code}")

        text = answer.args[0]
        self.assertIn("NUmer account Aruzhan, a***@nu.edu.kz?", text)
        self.assertIn("Only continue if you opened this link yourself in NUmer.", text)
        self.assertIn(t("link.shared", "en"), text)
        self.assertNotIn("will be joined", text)
        self.assertNotIn("aruzhan@", text)
        buttons = answer.kwargs["reply_markup"].inline_keyboard[0]
        self.assertEqual([b.text for b in buttons], ["Link", "Cancel"])
        self.assertEqual(
            [b.callback_data for b in buttons],
            [f"tglink:y:{code}", f"tglink:n:{code}"],
        )
        self.assertIn(f"telegram_link:{code}", self.redis.store)

    def test_question_counts_the_events_that_will_be_joined(self):
        self.preview.return_value = LinkPreview(None, 3)
        text = self._start(f"link_{_create(self.redis)}").args[0]
        self.assertIn("joined with the ones here: 3.", text)

    def test_code_without_email_names_your_account(self):
        text = self._start(f"link_{_create(self.redis, email=None)}").args[0]
        self.assertTrue(
            text.startswith("Link this Telegram account to your NUmer account?")
        )

    def test_a_known_refusal_is_told_without_a_question(self):
        self.preview.return_value = LinkPreview(LinkOutcome.TELEGRAM_TAKEN)
        answer = self._start(f"link_{_create(self.redis)}")
        self.assertEqual(answer.args[0], t("link.telegram_taken", "en"))
        self.assertNotIn("reply_markup", answer.kwargs)

    def test_unknown_code_is_expired(self):
        self.assertEqual(self._start("link_missing").args[0], t("link.expired", "en"))

    def test_texts_follow_the_telegram_language(self):
        for code, language in (("ru", "ru"), ("kk", "kz"), ("de", "en")):
            self.assertEqual(
                self._start("link_missing", code).args[0], t("link.expired", language)
            )

    def test_every_outcome_has_a_text(self):
        for outcome in LinkOutcome:
            key = f"link.{outcome.value}"
            self.assertNotEqual(t(key, "en"), key)


class BotChoiceTest(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        patcher = patch.object(telegram_link, "get_redis", return_value=self.redis)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _callback(self, data):
        return SimpleNamespace(
            data=data,
            from_user=SimpleNamespace(id=555, language_code="en"),
            bot=SimpleNamespace(send_message=AsyncMock()),
            message=SimpleNamespace(edit_text=AsyncMock()),
            answer=AsyncMock(),
        )

    def test_cancel_deletes_the_code(self):
        code = _create(self.redis)
        callback = self._callback(f"tglink:n:{code}")

        _run(telegram_link.handle_link_choice(callback, object()))

        callback.message.edit_text.assert_awaited_once_with(
            "Not linked.", reply_markup=None
        )
        callback.answer.assert_awaited_once()
        self.assertNotIn(f"telegram_link:{code}", self.redis.store)

    def test_confirm_of_missing_code_is_expired_without_db(self):
        callback = self._callback("tglink:y:missing")
        session = SimpleNamespace(commit=AsyncMock())

        _run(telegram_link.handle_link_choice(callback, session))

        callback.message.edit_text.assert_awaited_once_with(
            t("link.expired", "en"), reply_markup=None
        )
        callback.answer.assert_awaited_once()
        session.commit.assert_not_awaited()

    def test_callback_without_a_message_is_still_answered(self):
        code = _create(self.redis)
        callback = self._callback(f"tglink:n:{code}")
        callback.message = None

        _run(telegram_link.handle_link_choice(callback, object()))

        callback.answer.assert_awaited_once()
        self.assertNotIn(f"telegram_link:{code}", self.redis.store)

    def test_answer_to_an_inaccessible_message_is_sent_anew(self):
        code = _create(self.redis)
        callback = self._callback(f"tglink:n:{code}")
        callback.message = InaccessibleMessage(
            chat={"id": 555, "type": "private"}, message_id=1
        )

        _run(telegram_link.handle_link_choice(callback, object()))

        callback.bot.send_message.assert_awaited_once_with(
            555, "Not linked.", reply_markup=None
        )
        callback.answer.assert_awaited_once()
        self.assertNotIn(f"telegram_link:{code}", self.redis.store)

    def _confirm_failing(self, error):
        code = _create(self.redis)
        callback = self._callback(f"tglink:y:{code}")
        session = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
        with patch.object(telegram_link, "link_telegram", AsyncMock(side_effect=error)):
            _run(telegram_link.handle_link_choice(callback, session))
        return callback, session

    def test_database_error_rolls_back_and_says_try_again(self):
        error = OperationalError("select 1", {}, Exception("connection lost"))
        callback, session = self._confirm_failing(error)

        session.rollback.assert_awaited_once()
        session.commit.assert_not_awaited()
        callback.message.edit_text.assert_awaited_once_with(
            t("link.failed", "en"), reply_markup=None
        )
        callback.answer.assert_awaited_once()

    def test_other_errors_are_not_swallowed(self):
        with self.assertRaises(KeyError):
            self._confirm_failing(KeyError("boom"))

    def test_callback_is_answered_when_editing_fails(self):
        code = _create(self.redis)
        callback = self._callback(f"tglink:n:{code}")
        callback.message.edit_text.side_effect = RuntimeError("message is gone")

        with self.assertRaises(RuntimeError):
            _run(telegram_link.handle_link_choice(callback, object()))
        callback.answer.assert_awaited_once()


class TelegramOfferTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import httpx
        from app.db.session import get_session
        from app.web.auth import MiniAppUser, require_current_miniapp_user
        from app.web.flutter_auth import require_flutter_user
        from app.web.main import web_app

        self.redis = FakeRedis()
        self.session = AsyncMock()
        self.claims = SimpleNamespace(
            issuer=ISSUER,
            uid="uid",
            email="private@nu.edu.kz",
            email_verified=True,
            name="Name",
        )
        self.caller = SimpleNamespace(firebase_claims=self.claims)
        self.telegram = MiniAppUser(
            id=101,
            username="student",
            first_name="A",
            last_name="B",
            language_code="kk",
        )
        self.overrides = web_app.dependency_overrides
        self.flutter_auth = require_flutter_user
        self.miniapp_auth = require_current_miniapp_user
        self.enterContext(
            patch.dict(
                self.overrides,
                {
                    get_session: lambda: self.session,
                    require_flutter_user: lambda: self.caller,
                    require_current_miniapp_user: lambda: self.telegram,
                },
            )
        )
        self.limit = self.enterContext(
            patch("app.web.main._rl", new_callable=AsyncMock)
        )
        for router in ("auth", "flutter_auth"):
            self.enterContext(
                patch(f"app.web.routers.{router}.get_redis", return_value=self.redis)
            )
        self.enterContext(
            patch(
                "app.services.accounts.telegram_account_links.get_settings",
                return_value=SimpleNamespace(
                    miniapp_base_url="https://events.example/mini?lang=en"
                ),
            )
        )
        self.preview = self.enterContext(
            patch(
                "app.web.routers.flutter_auth.preview_link",
                return_value=LinkPreview(None),
            )
        )
        self.link = self.enterContext(
            patch(
                "app.web.routers.flutter_auth.link_telegram",
                return_value=LinkOutcome.LINKED,
            )
        )
        self.enterContext(
            patch(
                "app.web.routers.flutter_auth.linked_identity",
                return_value=SimpleNamespace(id=19),
            )
        )
        self.bot = AsyncMock()
        self.enterContext(
            patch("app.web.routers.flutter_auth.get_web_bot", return_value=self.bot)
        )
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=web_app),
                base_url="https://events.example",
            )
        )

    async def offer(self):
        response = await self.client.post(
            "/api/auth/numer-link", json={"telegram_id": 999, "id": 999}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["expires_in"], 600)
        url = response.json()["url"]
        self.assertRegex(url, r"^https://events.example/numer/[A-Za-z0-9_-]{22}$")
        code = url.split("/")[-1]
        key = f"telegram_offer:{code}"
        self.assertEqual(self.redis.expiries[key], 600)
        self.assertEqual(
            json.loads(self.redis.store[key]),
            {
                "id": 101,
                "first_name": "A",
                "last_name": "B",
                "username": self.telegram.username,
                "language_code": "kk",
            },
        )
        return f"/api/flutter/auth/telegram-offers/{code}"

    async def test_preview_then_confirm_once(self):
        path = await self.offer()
        for _ in range(2):
            response = await self.client.get(path)
            self.assertEqual(
                response.json(), {"telegram_linked": False, "telegram_name": "@student"}
            )
        self.link.assert_not_awaited()
        self.assertEqual(self.preview.await_args.kwargs["telegram_id"], 101)
        self.assertEqual(self.preview.await_args.kwargs["payload"].subject, "uid")

        delivered_after_commit = []

        async def send(*args, **kwargs):
            delivered_after_commit.append(self.session.commit.await_count)
            raise RuntimeError("bot unavailable")

        self.bot.send_message.side_effect = send
        response = await self.client.post(path)
        self.assertEqual(
            response.json(), {"telegram_linked": True, "telegram_name": "@student"}
        )
        self.assertEqual(self.link.await_args.kwargs["telegram_user"].id, 101)
        self.assertEqual(self.link.await_args.kwargs["payload"].issuer, ISSUER)
        self.assertEqual(delivered_after_commit, [1])
        notice = self.bot.send_message.await_args
        self.assertEqual(notice.args, (101, t("link.linked", "kz")))
        self.assertEqual(
            notice.kwargs["reply_markup"].inline_keyboard[0][0].callback_data,
            "tgunlink:ask:19",
        )
        for method in ("GET", "POST"):
            response = await self.client.request(method, path)
            self.assertEqual(response.status_code, 404)
            self.assertIn("detail", response.json())
            self.assertTrue(
                any(
                    call.args[1].endswith(f":telegram-offer-{method}")
                    for call in self.limit.await_args_list
                )
            )
        self.link.assert_awaited_once()

    async def test_both_sides_require_their_own_session(self):
        path = await self.offer()
        self.claims.email_verified = False
        self.assertEqual((await self.client.post(path)).status_code, 403)
        self.caller.firebase_claims = None
        for method in ("GET", "POST"):
            self.assertEqual((await self.client.request(method, path)).status_code, 403)
        del self.overrides[self.flutter_auth]
        del self.overrides[self.miniapp_auth]
        self.assertEqual(
            (await self.client.post("/api/auth/numer-link")).status_code, 401
        )
        for method in ("GET", "POST"):
            self.assertEqual((await self.client.request(method, path)).status_code, 401)
        self.assertEqual(len(self.redis.store), 1)
        self.link.assert_not_awaited()

    async def test_conflict_and_already_linked(self):
        self.telegram.username = None
        for outcome in (
            LinkOutcome.NUMER_TAKEN,
            LinkOutcome.TELEGRAM_TAKEN,
            LinkOutcome.ACCOUNT_DELETED,
            LinkOutcome.ALREADY_LINKED,
        ):
            path = await self.offer()
            self.preview.return_value = LinkPreview(outcome)
            self.link.return_value = outcome
            for method in ("GET", "POST"):
                response = await self.client.request(method, path)
                if outcome is LinkOutcome.ALREADY_LINKED:
                    self.assertEqual(
                        response.json(), {"telegram_linked": True, "telegram_name": "A"}
                    )
                else:
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json()["code"], outcome.value)
                    self.assertNotIn(self.claims.email, response.text)
            self.assertFalse(self.redis.store)

    async def test_commit_failure_rolls_back_without_notification(self):
        path = await self.offer()
        self.session.commit.side_effect = OperationalError("commit", {}, Exception())
        with self.assertRaises(OperationalError):
            await self.client.post(path)
        self.session.rollback.assert_awaited_once()
        self.bot.send_message.assert_not_awaited()
        self.assertFalse(self.redis.store)

    async def test_public_page_never_resolves_an_offer(self):
        code = (await self.offer()).split("/")[-1]
        page = await self.client.get(f"/numer/{code}")
        self.assertEqual(page.status_code, 200)
        self.assertIn(f"numer://t/{code}", page.text)
        for text in (
            "navigator.languages",
            "id6759787785",
            "app.anx.numer",
            "Settings",
            "Настройки",
            "Баптаулар",
        ):
            self.assertIn(text, page.text)
        self.assertNotIn(self.claims.email, page.text)
        self.assertNotIn("@student", page.text)
        self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertIn("default-src 'none'", page.headers["Content-Security-Policy"])
        for invalid in (
            code[:-1],
            code + "a",
            code[:-1] + "!",
            code + "%0A",
            "%3Cscript%3E",
        ):
            response = await self.client.get(f"/numer/{invalid}")
            self.assertEqual(response.status_code, 404)
        self.assertTrue(self.redis.store)
        self.preview.assert_not_awaited()
        self.link.assert_not_awaited()

    async def test_old_miniapp_routes_are_absent(self):
        for route in (
            "login",
            "register",
            "verify",
            "resend",
            "profile/logout",
            "forgot-password/request",
            "forgot-password/verify",
            "forgot-password/reset",
        ):
            self.assertEqual(
                (await self.client.post("/api/auth/" + route)).status_code, 404
            )

    async def test_legacy_password_does_not_authorize_private_endpoints(self):
        from app.models.user import User

        guest = User(
            telegram_id=101,
            role="user",
            is_verified=True,
            password_hash="legacy",
            has_identity=False,
        )
        with patch("app.web.auth.upsert_miniapp_user", return_value=guest):
            for path in (
                "/api/auth/profile",
                "/api/reminders",
                "/api/favorites",
                "/api/friends",
            ):
                response = await self.client.get(path)
                self.assertEqual(response.status_code, 403, path)
            for path in (
                "/api/events/token/favorite",
                "/api/events/token/reminders",
                "/api/events/token/reviews",
            ):
                response = await self.client.post(
                    path, json={"offset_minutes": 10, "score": 4}
                )
                self.assertEqual(response.status_code, 403, path)

    async def test_offer_paths_do_not_reach_access_log(self):
        import logging

        path = await self.offer()
        code = path.split("/")[-1]
        logger = logging.getLogger("uvicorn.access")
        with self.assertLogs(logger, level="INFO") as logged:
            for target in (path, f"/numer/{code}", "/health"):
                logger.info("GET %s HTTP/1.1", target)
        self.assertEqual(len(logged.output), 1)
        self.assertNotIn(code, logged.output[0])


if __name__ == "__main__":
    unittest.main()
