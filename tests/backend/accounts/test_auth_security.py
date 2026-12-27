import os

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")

import pytest
from fastapi import HTTPException
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from smtplib import SMTPRecipientsRefused

from app.models.user import User
from app.config import Settings
from app.web.auth import MiniAppUser
from app.web.schemas import UserResendRequest, UserVerifyRequest
from app.services.accounts import email as mail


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


@pytest.mark.parametrize(
    "send", [mail.send_verification_email, mail.send_password_reset_email]
)
def test_smtp_logs_omit_recipient_and_provider_error(send, caplog, mock_settings):
    address = "student@example.edu"
    smtp_settings = mock_settings.model_copy(update={"email_host": "smtp.example.edu"})
    with (
        patch.object(mail, "get_settings", return_value=smtp_settings),
        patch.object(mail.smtplib, "SMTP") as smtp_client,
        caplog.at_level("INFO", logger=mail.logger.name),
    ):
        smtp = smtp_client.return_value.__enter__.return_value
        send(address, "123456")
        assert smtp.send_message.call_args.args[0]["To"] == address

        smtp.send_message.side_effect = SMTPRecipientsRefused({address: (550, address)})
        with pytest.raises(RuntimeError, match="SMTP error"):
            send(address, "123456")

    assert "SMTPRecipientsRefused" in caplog.text
    assert address not in caplog.text


@pytest.mark.parametrize("language,catalog", [("ru", "ru"), ("kk", "kz"), (None, "en")])
def test_account_exists_email_is_localized_and_not_logged(
    language, catalog, caplog, mock_settings
):
    address = "student@example.edu"
    smtp_settings = mock_settings.model_copy(update={"email_host": "smtp.example.edu"})
    with (
        patch.object(mail, "get_settings", return_value=smtp_settings),
        patch.object(mail.smtplib, "SMTP") as smtp_client,
        caplog.at_level("INFO", logger=mail.logger.name),
    ):
        smtp = smtp_client.return_value.__enter__.return_value
        mail.send_account_exists_email(address, language)
        message = smtp.send_message.call_args.args[0]
        smtp.send_message.side_effect = SMTPRecipientsRefused({address: (550, address)})
        with pytest.raises(RuntimeError, match="SMTP error"):
            mail.send_account_exists_email(address, language)

    assert message["To"] == address
    assert message["Subject"] == mail.t("email.exists.subject", catalog)
    body = message.get_body(("plain",)).get_content()
    assert mail.t("email.exists.password", catalog) in body
    assert address not in caplog.text


def test_legacy_elevated_role_is_not_runtime_admin(mock_settings):
    from app.web.auth import effective_web_role

    user = User(id=2, telegram_id=2, role="mod" + "erator")
    with patch("app.web.auth.get_settings", return_value=mock_settings):
        assert effective_web_role(user, user.telegram_id) == "user"


def test_admin_role_is_only_elevated_runtime_role(mock_settings):
    from app.web.auth import effective_web_role

    user = User(id=2, telegram_id=2, role="admin")
    with patch("app.web.auth.get_settings", return_value=mock_settings):
        assert effective_web_role(user, user.telegram_id) == "admin"


def test_blank_media_storage_chat_id_is_unset():
    settings = Settings(
        bot_token="test:test",
        media_storage_chat_id="",
    )

    assert settings.media_storage_chat_id is None


@pytest.mark.anyio
async def test_verification_code_cannot_be_applied_to_another_email():
    from app.web.routers.auth import verify

    user = SimpleNamespace(id=1, email="owner@nu.edu.kz")
    session = AsyncMock()
    with patch("app.web.routers.auth.upsert_miniapp_user", return_value=user):
        with pytest.raises(HTTPException) as exc_info:
            await verify(
                UserVerifyRequest(email="attacker@nu.edu.kz", code="123456"),
                MiniAppUser(id=1001),
                session,
            )

    assert exc_info.value.status_code == 400
    session.execute.assert_not_awaited()


@pytest.mark.anyio
async def test_resend_cannot_redirect_code_to_another_email():
    from app.web.routers.auth import resend

    user = SimpleNamespace(id=1, email="owner@nu.edu.kz", is_verified=False)
    session = AsyncMock()
    with patch("app.web.routers.auth.upsert_miniapp_user", return_value=user):
        with pytest.raises(HTTPException) as exc_info:
            await resend(
                UserResendRequest(email="attacker@nu.edu.kz"),
                MiniAppUser(id=1001),
                session,
            )

    assert exc_info.value.status_code == 400
    session.execute.assert_not_awaited()


def test_get_real_ip_trusts_proxy_cidr(mock_settings):
    from app.web.auth import get_real_ip

    mock_settings.trusted_proxy_ips = ["172.0.0.0/8"]
    request = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.5"),
        headers={"x-forwarded-for": "203.0.113.10, 172.18.0.5"},
    )

    with patch("app.web.auth.get_settings", return_value=mock_settings):
        assert get_real_ip(request) == "203.0.113.10"
