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


if __name__ == "__main__":
    unittest.main()
