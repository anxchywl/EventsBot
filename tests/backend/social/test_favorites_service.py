import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

os.environ.setdefault("BOT_TOKEN", "123456:test-token")

from app.services.social.favorites import (  # noqa: E402
    get_favorite_event_ids,
    is_event_favorite,
)


def _run(coro):
    return asyncio.run(coro)


def _user():
    return SimpleNamespace(id=7)


class IsFavoriteTest(unittest.TestCase):
    def test_anonymous_user_is_never_favorite(self):
        session = AsyncMock()
        self.assertFalse(_run(is_event_favorite(session, None, 42)))
        session.scalar.assert_not_called()

    def test_present_row_means_favorite(self):
        session = AsyncMock()
        session.scalar = AsyncMock(return_value=1)
        self.assertTrue(_run(is_event_favorite(session, _user(), 42)))

    def test_absent_row_means_not_favorite(self):
        session = AsyncMock()
        session.scalar = AsyncMock(return_value=None)
        self.assertFalse(_run(is_event_favorite(session, _user(), 42)))


class FavoriteIdsTest(unittest.TestCase):
    def test_no_user_or_ids_short_circuits(self):
        session = AsyncMock()
        self.assertEqual(_run(get_favorite_event_ids(session, None, [1, 2])), set())
        self.assertEqual(_run(get_favorite_event_ids(session, _user(), [])), set())
        session.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
