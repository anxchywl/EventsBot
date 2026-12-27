import json
from unittest.mock import patch

import pytest
from aiogram import Bot, Dispatcher
from aiogram.exceptions import ClientDecodeError
from aiogram.methods import GetMe, GetUpdates

from app.services import heartbeat
from app.services.telegram.patient_session import PatientSession

READABLE = {
    "update_id": 7,
    "message": {
        "message_id": 1,
        "date": 1767225600,
        "chat": {"id": 5, "type": "private"},
        "text": "hello",
    },
}
UNREADABLE = {
    "update_id": 8,
    "message": {
        "message_id": 2,
        "date": 1767225600,
        "chat": {"id": 5, "type": "private"},
        "forward_origin": {"type": "from_the_future"},
    },
}


@pytest.fixture
def bot(tmp_path):
    with patch.object(heartbeat, "FOLDER", tmp_path / "beats"):
        yield Bot("123456:test-token", session=PatientSession())


def _read(bot, result, method=None):
    content = json.dumps({"ok": True, "result": result})
    return bot.session.check_response(bot, method or GetUpdates(), 200, content).result


def test_an_unreadable_update_is_passed_and_the_others_are_kept(bot):
    updates = _read(bot, [READABLE, UNREADABLE, {**READABLE, "update_id": 9}])

    assert [update.update_id for update in updates] == [7, 8, 9]
    assert updates[0].message.text == "hello"
    assert updates[1].message is None
    assert updates[2].message.text == "hello"


def test_every_answer_to_the_loop_beats(bot):
    _read(bot, [])
    assert (heartbeat.FOLDER / "polling").exists()


def test_other_answers_still_fail(bot):
    with pytest.raises(ClientDecodeError):
        _read(bot, {"id": "nobody"}, GetMe())
    with pytest.raises(ClientDecodeError):
        _read(bot, [{"message": {}}])


@pytest.mark.anyio
async def test_the_loop_goes_on_after_an_unreadable_update(bot):
    dispatcher = Dispatcher()
    seen = []

    @dispatcher.message()
    async def remember(message):
        seen.append(message.message_id)

    updates = _read(bot, [UNREADABLE, {**READABLE, "update_id": 9}])
    for update in updates:
        await dispatcher._process_update(bot=bot, update=update)
    assert seen == [1]
