from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.code import EmailVerificationCode
from app.models.identity import UserIdentity
from app.models.password_reset import PasswordResetCode
from app.models.reminder import Reminder
from app.models.user import User
from app.services.reminders import get_due_reminders
from app.services.accounts.security import hash_password
from app.web.auth import MiniAppUser, account_payload, require_verified_user
from app.web.routers import auth
from app.web.schemas import (
    ForgotPasswordResetBody,
    UserLoginRequest,
    UserRegisterRequest,
    UserResendRequest,
    UserVerifyRequest,
)

EMAIL = "aruzhan@nu.edu.kz"
PASSWORD = "Str0ng-Passw0rd!"
PASSWORD_HASH = hash_password(PASSWORD)
ISSUER = "https://securetoken.google.com/numer-test"
CODE = "123456"


@pytest.fixture(autouse=True)
def mail():
    sent = Mock()
    with (
        patch.object(auth, "check_rate_limit", AsyncMock()),
        patch.object(auth, "generate_6digit_code", return_value=CODE),
        patch.object(auth, "send_verification_email", sent.code),
        patch.object(auth, "send_account_exists_email", sent.exists),
    ):
        yield sent


def _telegram(telegram_id):
    return MiniAppUser(id=telegram_id, first_name="Test", language_code="en")


async def _account(make_user, session, telegram_id, email=EMAIL, **values):
    return await make_user(
        session,
        telegram_id=telegram_id,
        email=email,
        nickname=email.split("@")[0],
        password_hash=PASSWORD_HASH,
        **values,
    )


async def _numer_account(make_user, session, uid="uid-1", email=EMAIL):
    user = await make_user(session, telegram_id=-1, email=email)
    user.telegram_id = -user.id
    session.add(
        UserIdentity(user_id=user.id, provider_issuer=ISSUER, provider_subject=uid)
    )
    await session.flush()
    return user


async def _login(session, telegram_id, email=EMAIL):
    payload = UserLoginRequest(email=email, password=PASSWORD)
    return await auth.login(payload, _telegram(telegram_id), session)


async def _register(session, telegram_id, email=EMAIL):
    payload = UserRegisterRequest(email=email, password=PASSWORD)
    return await auth.register(payload, _telegram(telegram_id), session, "ru", "light")


async def _verify(session, telegram_id, email=EMAIL):
    payload = UserVerifyRequest(email=email, code=CODE)
    return await auth.verify(payload, _telegram(telegram_id), session)


@pytest.mark.anyio
async def test_logout_keeps_the_reminder_address(
    db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        user = await _account(make_user, session, 84001, role="admin")
        event = await make_event(
            session, user, await make_category(session), status="approved"
        )
        session.add(
            Reminder(
                user_id=user.id,
                event_id=event.id,
                remind_at=datetime.now(UTC) - timedelta(minutes=1),
                offset_minutes=60,
                reminder_type="before",
            )
        )
        await session.flush()

        await auth.logout(_telegram(84001), session)

        due = await get_due_reminders(session)
        assert [reminder.user.telegram_id for reminder in due] == [84001]
        payload = account_payload(user, 84001)
        assert payload["is_verified"] is False
        assert (payload["email"], payload["role"]) == (None, "user")
        with pytest.raises(HTTPException) as refused:
            await require_verified_user(_telegram(84001), session)
        assert refused.value.status_code == 403

        answer = await _login(session, 84001)

        assert answer.user["is_verified"] is True
        assert (answer.user["email"], answer.user["role"]) == (EMAIL, "admin")
        assert user.miniapp_logged_out_at is None


@pytest.mark.anyio
async def test_password_reset_logs_out_and_keeps_the_telegram_id(db_session, make_user):
    async with db_session() as session:
        user = await _account(make_user, session, 84002)
        now = datetime.now(UTC)
        session.add(
            PasswordResetCode(
                user_id=user.id,
                code_hash=auth.hash_code(CODE),
                expires_at=now + timedelta(minutes=10),
                resend_available_at=now,
                attempts_count=0,
                verified_at=now,
            )
        )
        await session.flush()
        body = ForgotPasswordResetBody(
            email=EMAIL, code=CODE, new_password="An0ther-Passw0rd!"
        )

        await auth.forgot_password_reset(body, _telegram(84002), session)

        assert user.telegram_id == 84002
        assert user.is_logged_out


@pytest.mark.anyio
async def test_login_joins_the_guest_and_brings_the_telegram_id(
    db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        guest = await make_user(session, telegram_id=84010, is_verified=False)
        account = await _account(make_user, session, -84010)
        event = await make_event(session, guest, await make_category(session))

        answer = await _login(session, 84010)

        assert answer.user["id"] == 84010
        assert account.telegram_id == 84010
        await session.refresh(event)
        assert event.creator_user_id == account.id


@pytest.mark.anyio
async def test_login_joins_a_telegram_user_linked_to_numer(db_session, make_user):
    async with db_session() as session:
        linked = await make_user(session, telegram_id=84011, is_verified=False)
        account = await _account(make_user, session, -5)
        session.add(
            UserIdentity(
                user_id=linked.id, provider_issuer=ISSUER, provider_subject="uid-1"
            )
        )
        await session.flush()

        await _login(session, 84011)

        assert await session.scalar(select(UserIdentity.user_id)) == account.id


@pytest.mark.anyio
async def test_login_refuses_two_numer_accounts(db_session, make_user):
    async with db_session() as session:
        linked = await make_user(session, telegram_id=84012, is_verified=False)
        account = await _numer_account(make_user, session)
        account.password_hash = PASSWORD_HASH
        session.add(
            UserIdentity(
                user_id=linked.id, provider_issuer=ISSUER, provider_subject="uid-2"
            )
        )
        await session.flush()

        with pytest.raises(HTTPException) as refused:
            await _login(session, 84012)

        assert refused.value.status_code == 409
        assert "/unlink" in refused.value.detail


@pytest.mark.anyio
async def test_login_never_joins_two_password_accounts(db_session, make_user):
    async with db_session() as session:
        first = await _account(make_user, session, 84013)
        second = await _account(make_user, session, -6, email="second@nu.edu.kz")
        second_id = second.id

        with pytest.raises(HTTPException) as refused:
            await _login(session, 84013, "second@nu.edu.kz")
        assert refused.value.status_code == 409
        assert first.telegram_id == 84013

        # after a logout it is a switch of accounts, and both stay whole
        await auth.logout(_telegram(84013), session)
        await _login(session, 84013, "second@nu.edu.kz")

        await session.refresh(first)
        assert first.telegram_id == -first.id
        assert (await session.get(User, second_id)).telegram_id == 84013


@pytest.mark.anyio
async def test_a_blocked_account_cannot_be_left_by_logging_in(db_session, make_user):
    async with db_session() as session:
        await make_user(session, telegram_id=84014, is_verified=False, is_blocked=True)
        account = await _account(make_user, session, -9)

        await _login(session, 84014)

        assert account.is_blocked is True


@pytest.mark.anyio
async def test_a_taken_email_answers_like_a_free_one(db_session, make_user, mail):
    async with db_session() as session:
        owner = await _numer_account(make_user, session)

        taken = await _register(session, 84020)
        free = await _register(session, 84021, "free@nu.edu.kz")

        assert taken.message.replace(EMAIL, "") == free.message.replace(
            "free@nu.edu.kz", ""
        )
        mail.exists.assert_called_once_with(EMAIL, "ru")
        mail.code.assert_called_once()
        assert mail.code.call_args.args[0] == "free@nu.edu.kz"
        codes = await session.scalar(
            select(func.count()).select_from(EmailVerificationCode)
        )
        assert codes == 2

        with pytest.raises(HTTPException) as early:
            await auth.resend(
                UserResendRequest(email=EMAIL), _telegram(84020), session, "en", "light"
            )
        assert early.value.status_code == 429
        with pytest.raises(HTTPException) as invalid:
            await _verify(session, 84020)
        assert invalid.value.detail == "Invalid verification code."
        await session.refresh(owner)
        assert (owner.password_hash, owner.telegram_id) == (None, -owner.id)
        assert (await _verify(session, 84021, "free@nu.edu.kz")).user["is_verified"]


@pytest.mark.anyio
async def test_registering_again_never_overwrites_the_old_account(
    db_session, make_user, mail
):
    async with db_session() as session:
        account = await _account(make_user, session, 84022)
        await auth.logout(_telegram(84022), session)

        await _register(session, 84022)
        mail.exists.assert_called_once()
        assert account.telegram_id == 84022

        await _register(session, 84022, "new@nu.edu.kz")

        await session.refresh(account)
        assert (account.email, account.is_verified) == (EMAIL, True)
        assert account.password_hash == PASSWORD_HASH
        assert account.telegram_id == -account.id
