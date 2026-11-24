import asyncio
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")

from app.main import ignore_old_presses  # noqa: E402


def test_a_press_from_before_a_restart_is_ignored():
    error = RuntimeError("Bad Request: query is too old and response timeout expired")
    assert asyncio.run(ignore_old_presses(SimpleNamespace(exception=error)))


def test_other_errors_stay_visible():
    with pytest.raises(ValueError):
        asyncio.run(ignore_old_presses(SimpleNamespace(exception=ValueError("no"))))
