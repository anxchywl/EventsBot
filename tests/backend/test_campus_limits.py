import asyncio
from types import SimpleNamespace

from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.web import main


def _request(path):
    return SimpleNamespace(
        url=SimpleNamespace(path=path),
        headers={},
        method="GET",
        client=SimpleNamespace(host="127.0.0.1"),
    )


def _limits_of(path, monkeypatch):
    asked = []

    async def count(_, key, limit, *__):
        asked.append((key.split(":")[1], limit))

    async def answer(_):
        return "ok"

    monkeypatch.setattr(main, "_rl", count)
    monkeypatch.setattr(main, "get_redis", lambda: None)
    assert asyncio.run(main.rate_limit(_request(path), answer)) == "ok"
    return asked


def test_covers_are_not_counted_with_other_requests_of_the_address(monkeypatch):
    assert _limits_of("/api/events/token/cover", monkeypatch) == []
    assert _limits_of("/api/events/token", monkeypatch) == [("global", 120)]


def test_a_busy_database_is_answered_instead_of_raised():
    answer = asyncio.run(main.database_busy(_request("/api/x"), PoolTimeout()))
    assert answer.status_code == 503
    assert answer.headers["Retry-After"] == "5"
    assert PoolTimeout in main.web_app.exception_handlers
