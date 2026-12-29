import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_telegram_link_db import (  # noqa: F401
    ISSUER,
    _bearer,
    _code,
    _confirm,
    _identity_owner,
    _provision,
    _telegram,
    firebase_verifier,
    redis,
)
from types import SimpleNamespace

from app.handlers import telegram_link
from app.localization import t
from app.models.event import Event
from app.models.identity import UserIdentity
from app.models.user import User
from app.services.accounts.account_deletion import FormerLink, apply_account_deletion
from app.services.catalog.review import find_moderator
from app.services.accounts.telegram_account_links import LinkPayload, preview_link
from app.web.routers.flutter_auth import delete_telegram_link, session_profile

pytestmark = pytest.mark.anyio


async def _press(session, telegram_id, data):
    callback = SimpleNamespace(
        data=data,
        from_user=_telegram(telegram_id),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )
    await telegram_link.handle_unlink_choice(callback, session)
    callback.answer.assert_awaited_once()
    call = callback.message.edit_text.await_args
    return call.args[0], call.kwargs["reply_markup"]


async def _command(session, telegram_id):
    message = SimpleNamespace(answer=AsyncMock(), from_user=_telegram(telegram_id))
    await telegram_link.handle_unlink_command(message, session)
    call = message.answer.await_args
    return call.args[0], call.kwargs.get("reply_markup")


async def _identity_id(session, uid):
    return await session.scalar(
        select(UserIdentity.id).where(UserIdentity.provider_subject == uid)
    )


async def test_link_joins_the_events_the_question_counted(
    db_session,
    make_user,
    make_category,
    make_event,
    redis,  # noqa: F811
):
    async with db_session() as session:
        telegram_user = await make_user(session, telegram_id=85001)
        holder = await _provision(session, "uid-events")
        category = await make_category(session)
        for title in ("One", "Two"):
            await make_event(session, holder, category, title=title)
        payload = LinkPayload(issuer=ISSUER, subject="uid-events", email=None)

        preview = await preview_link(session, payload=payload, telegram_id=85001)
        assert (preview.obstacle, preview.joined_events) == (None, 2)
        text = await _confirm(session, await _code(redis, "uid-events"), 85001)

        assert text == t("link.linked", "en")
        owners = await session.scalars(select(Event.creator_user_id))
        assert set(owners) == {telegram_user.id}


async def test_unlink_in_the_bot_then_link_to_another_telegram(
    db_session,
    make_user,
    make_category,
    make_event,
    redis,  # noqa: F811
):
    async with db_session() as session:
        first = await make_user(session, telegram_id=85002, email="a@nu.edu.kz")
        second = await make_user(session, telegram_id=85003, is_verified=False)
        first_id, second_id = first.id, second.id
        event = await make_event(session, first, await make_category(session))
        await _confirm(session, await _code(redis, "uid-u"), 85002)
        identity_id = await _identity_id(session, "uid-u")

        text, markup = await _command(session, 85002)
        assert text == t("unlink.question", "en")
        yes, no = [button.callback_data for button in markup.inline_keyboard[0]]
        assert yes == f"tgunlink:y:{identity_id}"
        assert (await _press(session, 85002, no))[0] == t("unlink.cancelled", "en")
        assert await _identity_owner(session, "uid-u") == first_id
        assert (await _press(session, 85003, yes))[0] == t("unlink.old_button", "en")

        assert (await _press(session, 85002, yes))[0] == t("unlink.unlinked", "en")

        assert await _identity_owner(session, "uid-u") is None
        assert (await _command(session, 85002))[0] == t("unlink.not_linked", "en")
        # the same verified email must not bring the link back on its own
        fresh = await _provision_with_email(session, "uid-u", "a@nu.edu.kz")
        assert fresh.id not in (first_id, second_id)
        assert fresh.telegram_id == -fresh.id
        await session.refresh(event)
        assert event.creator_user_id == first_id

        text = await _confirm(session, await _code(redis, "uid-u"), 85003)

        assert text == t("link.linked", "en")
        assert await _identity_owner(session, "uid-u") == second_id


async def _provision_with_email(session, uid, email):
    from app.web.flutter_auth import require_flutter_user

    return await require_flutter_user(
        authorization=_bearer(uid, email=email, email_verified=True), session=session
    )


async def test_link_again_to_the_same_telegram_and_old_buttons_die(
    db_session,
    make_user,
    redis,  # noqa: F811
):
    async with db_session() as session:
        user = await make_user(session, telegram_id=85004)
        await _confirm(session, await _code(redis, "uid-r"), 85004)
        old = await _identity_id(session, "uid-r")
        await _press(session, 85004, f"tgunlink:y:{old}")
        await session.refresh(user)
        assert user.numer_unlinked_at is not None

        await _confirm(session, await _code(redis, "uid-r"), 85004)

        await session.refresh(user)
        assert user.numer_unlinked_at is None
        text, _ = await _press(session, 85004, f"tgunlink:y:{old}")
        assert text == t("unlink.old_button", "en")
        new = await _identity_id(session, "uid-r")
        text, markup = await _press(session, 85004, f"tgunlink:ask:{new}")
        assert text == t("unlink.question", "en")
        assert markup is not None


async def test_unlink_from_the_app_is_repeatable(
    db_session,
    make_user,
    redis,  # noqa: F811
):
    async with db_session() as session:
        await make_user(session, telegram_id=85005)
        await _confirm(session, await _code(redis, "uid-app"), 85005)
        user = await _provision(session, "uid-app")
        assert (await session_profile(user=user)).telegram_linked is True

        user.moderates_until = datetime.now(UTC) + timedelta(days=1)
        await session.flush()
        answer = await delete_telegram_link(user=user, session=session)

        assert await find_moderator(session, 85005) is None
        assert json.loads(answer.model_dump_json()) == {
            "telegram_linked": False,
            "telegram_name": None,
        }
        fresh = await _provision(session, "uid-app")
        assert (await session_profile(user=fresh)).telegram_linked is False
        again = await delete_telegram_link(user=fresh, session=session)
        assert again.telegram_linked is False


async def test_a_blocked_account_cannot_be_left_by_unlinking(
    db_session,
    make_user,
    redis,  # noqa: F811
):
    async with db_session() as session:
        user = await make_user(session, telegram_id=85006)
        await _confirm(session, await _code(redis, "uid-b"), 85006)
        linked = await _provision(session, "uid-b")
        user.is_blocked = True
        await session.flush()
        identity_id = await _identity_id(session, "uid-b")

        text, _ = await _press(session, 85006, f"tgunlink:y:{identity_id}")
        assert text == t("unlink.blocked", "en")
        with pytest.raises(HTTPException) as refused:
            await delete_telegram_link(user=linked, session=session)
        assert refused.value.status_code == 403
        assert await _identity_owner(session, "uid-b") == user.id


async def test_native_token_cannot_unlink(db_session):
    with pytest.raises(HTTPException) as refused:
        await delete_telegram_link(
            user=SimpleNamespace(id=1, telegram_id=-1), session=None
        )
    assert refused.value.status_code == 403


@pytest.mark.parametrize("verified", [True, False])
async def test_legacy_passwords_join_with_numer_email(
    verified,
    db_session,
    make_user,
    redis,  # noqa: F811
):
    async with db_session() as session:
        telegram = await make_user(
            session, telegram_id=85007, email="old@nu.edu.kz", password_hash="old"
        )
        holder = await _provision(session, "uid-p")
        holder.email = "numer@nu.edu.kz"
        holder.password_hash = "hash"
        holder.is_verified = verified
        await session.flush()

        text = await _confirm(session, await _code(redis, "uid-p"), 85007)

        assert text == t("link.linked", "en")
        assert await _identity_owner(session, "uid-p") == telegram.id
        assert telegram.email == "numer@nu.edu.kz"
        assert telegram.password_hash == "hash"


async def test_deleting_the_numer_account_names_who_to_tell(
    db_session,
    make_user,
    redis,  # noqa: F811
):
    async with db_session() as session:
        user = await make_user(session, telegram_id=85008)
        await _confirm(session, await _code(redis, "uid-d"), 85008)

        former = await apply_account_deletion(
            session, event_id="deleted_uid-d", issuer=ISSUER, subject="uid-d"
        )

        assert former == FormerLink(telegram_id=85008, language_code="en")
        assert await session.get(User, user.id) is user
        await _provision(session, "uid-e")
        nobody = await apply_account_deletion(
            session, event_id="deleted_uid-e", issuer=ISSUER, subject="uid-e"
        )
        assert nobody is None
