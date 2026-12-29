import asyncio
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")

from aiogram.exceptions import TelegramAPIError  # noqa: E402

from app.handlers import start  # noqa: E402
from app.localization import t  # noqa: E402
from app.services.telegram import bot_profile  # noqa: E402

URL = "https://events.example"


class FakeBot:
    def __init__(self, description="", short="", fails=False):
        self.calls = []
        self.description = description
        self.short = short
        self.fails = fails

    async def me(self):
        return SimpleNamespace(username="test_bot")

    async def get_my_description(self, language_code=None):
        return SimpleNamespace(description=self.description)

    async def get_my_short_description(self, language_code=None):
        return SimpleNamespace(short_description=self.short)

    def __getattr__(self, name):
        async def call(*args, **kwargs):
            if self.fails:
                raise TelegramAPIError(method=None, message="refused")
            self.calls.append((name, args, kwargs))

        return call


@pytest.mark.parametrize(
    ("code", "language"), [("ru", "ru"), ("kk", "kz"), ("de", "en"), (None, "en")]
)
def test_start_answers_in_the_language_of_the_person(monkeypatch, code, language):
    async def allowed(*_):
        return True

    async def user(*_):
        return SimpleNamespace(telegram_id=1, has_identity=True)

    answers = []

    async def answer(text, **kwargs):
        answers.append((text, kwargs))
        return SimpleNamespace(message_id=5)

    monkeypatch.setattr(start, "check_bot_rate_limit", allowed)
    monkeypatch.setattr(start, "upsert_user_from_telegram", user)
    monkeypatch.setattr(
        start, "get_settings", lambda: SimpleNamespace(miniapp_base_url=URL)
    )
    # a refused menu button must not cost the person the answer
    message = SimpleNamespace(
        bot=FakeBot(fails=True),
        chat=SimpleNamespace(id=1),
        from_user=SimpleNamespace(id=1, language_code=code),
        answer=answer,
    )

    asyncio.run(start.send_main_menu(message, None))

    text, kwargs = answers[0]
    assert text == t("start.welcome", language)
    rows = kwargs["reply_markup"].inline_keyboard
    assert rows[0][0].web_app.url == URL
    assert rows[0][0].text == t("start.button.open", language)
    assert rows[1][0].url.startswith("https://t.me/test_bot?startgroup=")


def test_the_profile_is_set_in_three_languages():
    bot = FakeBot()
    asyncio.run(bot_profile.update_bot_profile(bot, URL))
    names = [name for name, _, _ in bot.calls]
    assert names.count("set_my_description") == 3
    assert names.count("set_my_short_description") == 3
    assert names.count("set_my_commands") == 6
    assert names.count("set_chat_menu_button") == 1


def test_an_unchanged_description_is_not_sent_again():
    bot = FakeBot(t("bot.description", "en"), t("bot.short", "en"))
    asyncio.run(bot_profile.update_bot_profile(bot, URL))
    names = [name for name, _, _ in bot.calls]
    assert names.count("set_my_description") == 2
    assert names.count("set_my_short_description") == 2


def test_a_refused_profile_does_not_stop_the_bot():
    asyncio.run(bot_profile.update_bot_profile(FakeBot(fails=True), URL))


@pytest.mark.parametrize("language", ["en", "ru", "kz"])
def test_profile_texts_fit_the_limits_of_telegram(language):
    assert len(t("bot.description", language)) <= 512
    assert len(t("bot.short", language)) <= 120
    for name in bot_profile.PRIVATE_COMMANDS + bot_profile.GROUP_COMMANDS:
        assert t(f"bot.command.{name}", language) != f"bot.command.{name}"


@pytest.mark.parametrize("language", ["en", "ru", "kk"])
@pytest.mark.parametrize("command", [start.handle_start, start.handle_link_command])
def test_private_menu_offers_only_the_senders_telegram(monkeypatch, language, command):
    from unittest.mock import AsyncMock

    sender = SimpleNamespace(id=42, language_code=language)
    message = SimpleNamespace(
        from_user=sender, chat=SimpleNamespace(id=42), bot=FakeBot(), answer=AsyncMock()
    )
    user = SimpleNamespace(telegram_id=42, has_identity=False)
    offer = AsyncMock(return_value=URL + "/numer/" + "a" * 22)
    monkeypatch.setattr(
        start, "get_settings", lambda: SimpleNamespace(miniapp_base_url=URL)
    )
    monkeypatch.setattr(start, "check_bot_rate_limit", AsyncMock(return_value=True))
    monkeypatch.setattr(
        start, "upsert_user_from_telegram", AsyncMock(return_value=user)
    )
    monkeypatch.setattr(start, "create_offer_url", offer)
    monkeypatch.setattr(start, "get_redis", lambda: None)
    asyncio.run(command(message, None, AsyncMock()))
    offer.assert_awaited_once_with(None, sender)
    rows = message.answer.await_args.kwargs["reply_markup"].inline_keyboard
    catalog = "kz" if language == "kk" else language
    assert message.answer.await_args.args[0] == t("start.link_required", catalog)
    assert rows[0][0].text == t("start.button.link", catalog)
    assert rows[0][0].url == offer.return_value
    assert rows[1][0].web_app.url == URL
    assert "link" in bot_profile.PRIVATE_COMMANDS
    user.has_identity = True
    asyncio.run(start.handle_link_command(message, None, AsyncMock()))
    assert message.answer.await_args.args[0] == t("link.already_linked", catalog)
    offer.assert_awaited_once()
