from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.friend import Friendship
from app.models.identity import UserIdentity
from app.models.rating import Rating
from app.models.user import User
from app.services.social.friends import friend_counts, friend_ids
from app.services.social.reviews import event_rating_summary
from app.web.routers.admin import get_admin_stats
from app.services.accounts.telegram_account_links import linked_identity
from app.web.auth import (
    MiniAppUser,
    account_payload,
    require_verified_user,
    upsert_miniapp_user,
)
from app.web.routers import auth, flutter_auth
from test_telegram_link_db import (
    _bearer,
    firebase_verifier,  # noqa: F401
    redis,  # noqa: F401
)
from app.web.flutter_auth import require_flutter_user

pytestmark = pytest.mark.anyio


async def test_only_an_identity_unlocks_the_profile_and_unlink_locks_it_again(
    db_session, make_user, redis
):
    telegram = MiniAppUser(
        id=84001, username="student", first_name="A", language_code="ru"
    )
    async with db_session() as session:
        legacy = await make_user(
            session,
            telegram_id=telegram.id,
            email="old@nu.edu.kz",
            password_hash="old",
            is_verified=True,
            miniapp_logged_out_at=datetime.now(UTC),
        )
        guest = await upsert_miniapp_user(session, telegram)
        payload = account_payload(guest, telegram.id)
        assert payload["is_verified"] is False
        assert payload["email"] is payload["nickname"] is None
        with pytest.raises(HTTPException) as denied:
            await require_verified_user(telegram, session)
        assert denied.value.status_code == 403
        await make_user(session, telegram_id=84002, nickname="aruzhan")
        numer = await require_flutter_user(
            authorization=_bearer(
                "uid-offer", email="aruzhan@nu.edu.kz", email_verified=True
            ),
            session=session,
        )
        previous_id = numer.id
        with (
            patch.object(auth, "get_redis", return_value=redis),
            patch(
                "app.services.accounts.telegram_account_links.get_settings",
                return_value=SimpleNamespace(
                    miniapp_base_url="https://events.example/app"
                ),
            ),
        ):
            offer = await auth.create_numer_link(telegram)
        code = offer.url.split("/")[-1]
        preview = await flutter_auth.preview_telegram_offer(code, numer, session)
        assert preview.telegram_name == "@student"
        assert not preview.telegram_linked
        assert await linked_identity(session, telegram.id) is None
        with patch.object(flutter_auth, "get_web_bot", return_value=AsyncMock()) as bot:
            result = await flutter_auth.accept_telegram_offer(code, numer, session)
        assert result.telegram_linked
        bot.return_value.send_message.assert_awaited_once()
        assert await session.get(User, previous_id) is None
        linked = await require_verified_user(telegram, session)
        assert linked.id == legacy.id
        profile = await auth.get_profile(linked, session)
        assert profile.is_verified
        assert profile.email == "aruzhan@nu.edu.kz"
        assert profile.nickname == "aruzhan1"
        assert account_payload(linked, telegram.id)["is_verified"] is True
        caller = await require_flutter_user(
            authorization=_bearer(
                "uid-offer", email="aruzhan@nu.edu.kz", email_verified=True
            ),
            session=session,
        )
        assert (await flutter_auth.session_profile(caller)).telegram_name == "@student"
        with pytest.raises(HTTPException) as replay:
            await flutter_auth.accept_telegram_offer(code, caller, session)
        assert replay.value.status_code == 404

        await auth.delete_numer_link(telegram, session)
        assert await linked_identity(session, telegram.id) is None
        # numer keeps everything, this telegram is a stranger again
        assert linked.telegram_id == -linked.id
        assert linked.email == "aruzhan@nu.edu.kz"
        with pytest.raises(HTTPException) as denied:
            await require_verified_user(telegram, session)
        assert denied.value.status_code == 403


async def test_link_creates_a_telegram_row_and_keeps_a_nickname_on_relink(db_session):
    from app.services.accounts.telegram_account_links import LinkPayload, link_telegram
    from aiogram.types import User as TelegramUser

    async with db_session() as session:
        telegram = TelegramUser(id=84003, first_name="Dana", is_bot=False)
        payload = LinkPayload("issuer", "student", None)
        await link_telegram(session, telegram_user=telegram, payload=payload)
        user = await session.scalar(select(User).where(User.telegram_id == telegram.id))
        assert user.nickname == "Dana"
        assert not user.is_verified
        assert account_payload(user, telegram.id)["is_verified"] is True
        await auth.delete_numer_link(MiniAppUser(id=telegram.id), session)
        await link_telegram(
            session,
            telegram_user=telegram,
            payload=LinkPayload("issuer", "another", "next@nu.edu.kz"),
        )
        again = await session.scalar(
            select(User).where(User.telegram_id == telegram.id)
        )
        assert again.id != user.id
        assert again.nickname and again.nickname != "Dana"
        assert again.email == "next@nu.edu.kz"


async def test_social_and_admin_counts_follow_identities(
    db_session, make_user, make_event, make_category
):
    async with db_session() as session:
        viewer = await make_user(session, telegram_id=84004, is_verified=False)
        legacy = await make_user(session, telegram_id=84005, password_hash="old")
        linked = await make_user(session, telegram_id=84006, is_verified=False)
        event = await make_event(session, viewer, await make_category(session))
        before = await get_admin_stats(viewer, session)
        for user in (viewer, linked):
            session.add(
                UserIdentity(
                    user_id=user.id,
                    provider_issuer="issuer",
                    provider_subject=str(user.id),
                )
            )
        for user, score in ((legacy, 1), (linked, 5)):
            session.add(Friendship(user_id=viewer.id, friend_user_id=user.id))
            session.add(Rating(user_id=user.id, event_id=event.id, score=score))
        await session.flush()

        assert await friend_ids(session, viewer.id) == {linked.id}
        assert await friend_counts(session, [viewer.id, legacy.id, linked.id]) == {
            viewer.id: 1,
            legacy.id: 0,
            linked.id: 1,
        }
        summary = await event_rating_summary(session, event.id)
        assert summary["average_rating"] == 5
        assert summary["rating_count"] == summary["review_count"] == 1
        stats = await get_admin_stats(viewer, session)
        assert stats.total_nu_accounts == before.total_nu_accounts + 2

        await auth.delete_numer_link(MiniAppUser(id=linked.telegram_id), session)
        assert await friend_ids(session, viewer.id) == {linked.id}
        assert (await event_rating_summary(session, event.id))["review_count"] == 1
        stats = await get_admin_stats(viewer, session)
        assert stats.total_nu_accounts == before.total_nu_accounts + 2
