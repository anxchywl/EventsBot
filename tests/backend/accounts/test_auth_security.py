import os

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")

import pytest
from unittest.mock import patch
from types import SimpleNamespace

from app.models.user import User
from app.config import Settings


@pytest.fixture
def mock_settings():
    return Settings(
        admin_ids=[111],
        bot_token="test:test",
        app_timezone="UTC",
        web_base_url="http://test",
        jwt_secret="test",
        bot_webhook_url="http://test",
        miniapp_url="http://test",
    )


def test_legacy_elevated_role_is_not_runtime_admin(mock_settings):
    from app.web.auth import effective_web_role

    user = User(id=2, telegram_id=2, role="mod" + "erator")
    with patch("app.web.auth.get_settings", return_value=mock_settings):
        assert effective_web_role(user, user.telegram_id) == "user"


def test_admin_role_is_only_elevated_runtime_role(mock_settings):
    from app.web.auth import effective_web_role

    user = User(id=2, telegram_id=2, role="admin", has_identity=True)
    with patch("app.web.auth.get_settings", return_value=mock_settings):
        assert effective_web_role(user, user.telegram_id) == "admin"


def test_blank_media_storage_chat_id_is_unset():
    settings = Settings(
        bot_token="test:test",
        media_storage_chat_id="",
    )

    assert settings.media_storage_chat_id is None


def test_get_real_ip_trusts_proxy_cidr(mock_settings):
    from app.web.auth import get_real_ip

    mock_settings.trusted_proxy_ips = ["172.0.0.0/8"]
    request = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.5"),
        headers={"x-forwarded-for": "203.0.113.10, 172.18.0.5"},
    )

    with patch("app.web.auth.get_settings", return_value=mock_settings):
        assert get_real_ip(request) == "203.0.113.10"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "telegram_id,linked,allowed",
    [(112, False, False), (112, True, True), (111, False, True)],
)
async def test_account_access_uses_identity_and_configured_admins(
    mock_settings, telegram_id, linked, allowed
):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock

    from fastapi import HTTPException
    from app.web.auth import (
        MiniAppUser,
        account_payload,
        require_verified_user,
        require_verified_user_allow_blocked,
    )

    user = User(
        telegram_id=telegram_id,
        email="private@nu.edu.kz",
        password_hash="legacy",
        nickname="nickname",
        role="user",
        has_identity=linked,
        is_verified=not linked,
        miniapp_logged_out_at=datetime.now(UTC) if linked else None,
    )
    with (
        patch("app.web.auth.get_settings", return_value=mock_settings),
        patch("app.web.auth.upsert_miniapp_user", return_value=user),
    ):
        payload = account_payload(user, telegram_id)
        assert payload["is_verified"] is linked
        assert payload["email"] == (user.email if linked else None)
        assert payload["nickname"] == (user.nickname if linked else None)
        for guard in (require_verified_user, require_verified_user_allow_blocked):
            if allowed:
                assert await guard(MiniAppUser(id=telegram_id), AsyncMock()) is user
            else:
                with pytest.raises(HTTPException) as error:
                    await guard(MiniAppUser(id=telegram_id), AsyncMock())
                assert error.value.status_code == 403
