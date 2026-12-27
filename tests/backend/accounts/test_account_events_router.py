import hashlib
import hmac
import json
import logging
import os
import time
from unittest.mock import AsyncMock, patch

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("MINIAPP_SESSION_TTL_SECONDS", "86400")

import httpx  # noqa: E402
import pytest  # noqa: E402
from numer_identity import AccountEvent  # noqa: E402

from app.config import Settings, get_settings  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.localization import t  # noqa: E402
from app.services.accounts.account_deletion import FormerLink, handle_account_event  # noqa: E402
from app.web.main import web_app  # noqa: E402
from app.web.routers import account_events  # noqa: E402

PATH = "/internal/v1/account-events"
TEST_SECRET = "account-events-test-secret"
ISSUER = "https://securetoken.google.com/numer-test"


class UntouchableSession:
    def __getattr__(self, name):
        raise AssertionError(f"session.{name} used before the signature was checked")


def _settings(secret: str | None = TEST_SECRET) -> Settings:
    values = {"BOT_TOKEN": "123456:test-token", "FIREBASE_PROJECT_ID": "numer-test"}
    if secret is not None:
        values["ACCOUNT_EVENTS_SECRET"] = secret
    return Settings(**values)


def _body(**overrides) -> bytes:
    payload = {
        "id": "deleted_uid-1",
        "type": "account.deleted",
        "issuer": ISSUER,
        "subject": "uid-1",
        "occurredAt": "2026-11-28T10:00:00.000Z",
    }
    payload.update(overrides)
    return json.dumps(payload).encode()


def _signature(body: bytes, timestamp: int, secret: str = TEST_SECRET) -> str:
    digest = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},v1={digest}"


@pytest.fixture
def override():
    def _apply(settings: Settings, session) -> None:
        async def _session():
            yield session

        web_app.dependency_overrides[get_settings] = lambda: settings
        web_app.dependency_overrides[get_session] = _session

    yield _apply
    web_app.dependency_overrides.clear()


async def _post(body: bytes, signature: str | None) -> httpx.Response:
    headers = {"content-type": "application/json"}
    if signature is not None:
        headers["x-numer-signature"] = signature
    transport = httpx.ASGITransport(app=web_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(PATH, content=body, headers=headers)


@pytest.mark.anyio
async def test_missing_secret_answers_503(override):
    override(_settings(secret=None), UntouchableSession())
    body = _body()
    response = await _post(body, _signature(body, int(time.time())))
    assert response.status_code == 503


@pytest.mark.anyio
async def test_blank_secret_answers_503(override):
    override(_settings(secret="  "), UntouchableSession())
    body = _body()
    response = await _post(body, _signature(body, int(time.time())))
    assert response.status_code == 503


@pytest.mark.anyio
async def test_bad_signature_answers_401_without_session(override):
    override(_settings(), UntouchableSession())
    body = _body()
    response = await _post(body, _signature(body, int(time.time()), "other-secret"))
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid signature"}


@pytest.mark.anyio
async def test_missing_signature_answers_401_without_session(override):
    override(_settings(), UntouchableSession())
    response = await _post(_body(), None)
    assert response.status_code == 401


@pytest.mark.anyio
async def test_stale_timestamp_answers_401_without_session(override):
    override(_settings(), UntouchableSession())
    body = _body()
    response = await _post(body, _signature(body, int(time.time()) - 301))
    assert response.status_code == 401


@pytest.mark.anyio
async def test_tampered_body_answers_401_without_session(override):
    override(_settings(), UntouchableSession())
    body = _body()
    signature = _signature(body, int(time.time()))
    response = await _post(_body(subject="uid-2"), signature)
    assert response.status_code == 401


@pytest.mark.anyio
async def test_processed_event_answers_204_without_handling(override):
    session = AsyncMock()
    override(_settings(), session)
    body = _body()
    with (
        patch.object(account_events, "is_processed", AsyncMock(return_value=True)),
        patch.object(account_events, "handle_account_event", AsyncMock()) as handle,
    ):
        response = await _post(body, _signature(body, int(time.time())))
    assert response.status_code == 204
    handle.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.anyio
async def test_new_event_is_handled_and_committed(override):
    session = AsyncMock()
    override(_settings(), session)
    body = _body()
    with (
        patch.object(account_events, "is_processed", AsyncMock(return_value=False)),
        patch.object(
            account_events, "handle_account_event", AsyncMock(return_value=None)
        ) as handle,
    ):
        response = await _post(body, _signature(body, int(time.time())))
    assert response.status_code == 204
    event = handle.await_args.args[1]
    assert (event.id, event.subject) == ("deleted_uid-1", "uid-1")
    assert handle.await_args.args[0] is session
    session.commit.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize("error", [None, OSError("no network")])
async def test_former_telegram_account_is_told_after_the_commit(override, error):
    session = AsyncMock()
    override(_settings(), session)
    body = _body()
    bot = AsyncMock()

    async def send(*args, **kwargs):
        session.commit.assert_awaited_once()
        if error is not None:
            raise error

    bot.send_message.side_effect = send
    former = FormerLink(telegram_id=4242, language_code="ru")
    with (
        patch.object(account_events, "is_processed", AsyncMock(return_value=False)),
        patch.object(
            account_events, "handle_account_event", AsyncMock(return_value=former)
        ),
        patch.object(account_events, "get_web_bot", return_value=bot),
    ):
        response = await _post(body, _signature(body, int(time.time())))
    assert response.status_code == 204
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args == (
        4242,
        t("unlink.account_deleted", "ru"),
    )


@pytest.mark.anyio
async def test_padded_secret_verifies_with_the_stripped_value(override):
    override(_settings(secret=f"  {TEST_SECRET}\n"), AsyncMock())
    body = _body()
    with (
        patch.object(account_events, "is_processed", AsyncMock(return_value=True)),
    ):
        response = await _post(body, _signature(body, int(time.time())))
    assert response.status_code == 204


def test_unset_project_id_matches_no_issuer():
    settings = Settings(**{"BOT_TOKEN": "123456:test-token"})
    assert account_events._expected_issuer(settings) == ""


def test_route_is_absent_from_openapi_schema():
    paths = web_app.openapi()["paths"]
    assert "/api/events" in paths
    assert PATH not in paths


def _event(event_type: str, issuer: str) -> AccountEvent:
    return AccountEvent("deleted_uid-9", event_type, issuer, "uid-9", "2026-11-28")


@pytest.mark.anyio
async def test_deletion_for_another_issuer_warns_with_the_event_id(override, caplog):
    override(_settings(), UntouchableSession())
    body = _body(issuer="https://securetoken.google.com/numer-other")
    with caplog.at_level(logging.WARNING, logger=account_events.__name__):
        response = await _post(body, _signature(body, int(time.time())))
    assert response.status_code == 503
    assert [record.getMessage() for record in caplog.records] == [
        "account deletion ignored for another issuer: deleted_uid-1"
    ]


@pytest.mark.anyio
async def test_disabled_event_is_stored_without_warning(caplog):
    session = AsyncMock()
    with caplog.at_level(
        logging.WARNING, logger="app.services.accounts.account_deletion"
    ):
        await handle_account_event(session, _event("account.disabled", ISSUER))
    assert caplog.records == []
    session.execute.assert_awaited_once()
