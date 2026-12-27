import os
import time
from unittest.mock import patch

from app.services import heartbeat
from app.web.limiter import limit_name


def test_the_bot_is_alive_only_while_every_loop_beats(tmp_path):
    now = time.time()
    with patch.object(heartbeat, "FOLDER", tmp_path / "beats"):
        assert not heartbeat.is_alive(now)
        heartbeat.beat("cards")
        assert not heartbeat.is_alive(now)
        heartbeat.beat("reminders")
        assert not heartbeat.is_alive(now)
        heartbeat.beat("polling")
        assert heartbeat.is_alive(now)
        long_ago = now - heartbeat.SILENCE_SECONDS - 1
        os.utime(heartbeat.FOLDER / "cards", (long_ago, long_ago))
        assert not heartbeat.is_alive(now)


def test_a_limit_is_named_without_the_person():
    assert limit_name("rate:ip:203.0.113.9:login") == "ip:login"
    assert limit_name("rate:ip:2001:db8::1:login") == "ip:login"
    assert limit_name("rate:email:a@example.edu:register") == "email:register"
    assert limit_name("rate:global:203.0.113.9") == "global"
    assert limit_name("rate:global:2001:db8::1") == "global"
