from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

import app.models  # noqa: F401
from app.db.base import Base
from app.models.audit import AuditLog, UserActivityLog
from app.models.code import EmailVerificationCode
from app.models.comment import Comment
from app.models.event_notice import EventNotice
from app.models.favorite import Favorite
from app.models.friend import FriendInvite, FriendRequest, Friendship, PrivacySettings
from app.models.identity import UserIdentity
from app.models.moderation import ModerationLog
from app.models.rating import Rating
from app.models.reminder import Reminder
from app.models.user import User
from app.services.accounts import account_join
from app.services.accounts.account_join import JoinRefusal, join_accounts, lock_users

SOON = datetime.now(UTC) + timedelta(days=1)
ISSUER = "https://securetoken.google.com/numer-test"
SOCIAL_COLUMNS = {
    ("friendships", "user_id"),
    ("friendships", "friend_user_id"),
    ("friend_requests", "requester_id"),
    ("friend_requests", "recipient_id"),
    ("privacy_settings", "user_id"),
}


def _reminder(user, event, offset=60, status="scheduled"):
    return Reminder(
        user_id=user.id,
        event_id=event.id,
        remind_at=SOON,
        offset_minutes=offset,
        reminder_type="before",
        status=status,
    )


def _identity(user, subject, issuer=ISSUER):
    return UserIdentity(
        user_id=user.id, provider_issuer=issuer, provider_subject=subject
    )


async def _numer_user(make_user, session, **values):
    user = await make_user(session, telegram_id=-1, is_verified=False, **values)
    user.telegram_id = -user.id
    await session.flush()
    return user


async def _join(session, survivor, absorbed):
    await session.flush()
    users = await lock_users(session, (survivor.id, absorbed.id))
    return await join_accounts(
        session, survivor=users[survivor.id], absorbed=users[absorbed.id]
    )


async def _all(session, column, *where):
    return sorted((await session.scalars(select(column).where(*where))).all())


# a new table that points at a user fails here until the join knows it
def test_every_reference_to_a_user_is_joined():
    references = {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
        for key in column.foreign_keys
        if key.target_fullname == "users.id"
    }
    handled = {
        (column.class_.__tablename__, column.key)
        for column in account_join.MOVED_COLUMNS + account_join.DROPPED_COLUMNS
    }
    assert references == handled | SOCIAL_COLUMNS


# the bot link absorbs the numer user, the login absorbs the telegram user
@pytest.mark.anyio
@pytest.mark.parametrize("telegram_is_absorbed", [False, True])
async def test_everything_moves_and_the_telegram_side_wins(
    db_session, make_user, make_category, make_event, telegram_is_absorbed
):
    async with db_session() as session:
        telegram = await make_user(session, telegram_id=83001, is_verified=False)
        numer = await _numer_user(make_user, session)
        other = await make_user(session, telegram_id=83002)
        category = await make_category(session)
        shared, only_numer = [
            await make_event(session, other, category, title=title)
            for title in ("Shared", "Only NUmer")
        ]
        own = [await make_event(session, user, category) for user in (telegram, numer)]
        own[0].approved_by_user_id = numer.id
        session.add_all(
            [
                Favorite(user_id=telegram.id, event_id=shared.id),
                Favorite(user_id=numer.id, event_id=shared.id),
                Favorite(user_id=numer.id, event_id=only_numer.id),
                _reminder(telegram, shared, 60),
                _reminder(numer, shared, 30),
                _reminder(numer, only_numer, 30),
                Rating(user_id=telegram.id, event_id=shared.id, score=5),
                Rating(user_id=numer.id, event_id=shared.id, score=1),
                Comment(user_id=numer.id, event_id=shared.id, content="dropped"),
                Comment(user_id=numer.id, event_id=only_numer.id, content="moved"),
                ModerationLog(
                    event_id=own[0].id, actor_user_id=numer.id, action="approved"
                ),
                AuditLog(
                    actor_user_id=numer.id,
                    action="block",
                    target_type="user",
                    target_id=str(numer.id),
                ),
                UserActivityLog(user_id=numer.id, action="login"),
                _identity(numer, "uid-moves"),
            ]
        )
        other.blocked_by_admin_id = numer.id
        survivor, absorbed = (
            (numer, telegram) if telegram_is_absorbed else (telegram, numer)
        )
        absorbed_id = absorbed.id

        assert await _join(session, survivor, absorbed) is None

        me = survivor.id
        session.expire_all()
        for row in (shared, only_numer, *own, other):
            await session.refresh(row)
        assert await session.get(User, absorbed_id) is None
        assert (await session.get(User, me)).telegram_id == 83001
        assert await _all(session, Favorite.event_id, Favorite.user_id == me) == sorted(
            [shared.id, only_numer.id]
        )
        reminders = await session.execute(
            select(Reminder.event_id, Reminder.offset_minutes).where(
                Reminder.user_id == me
            )
        )
        assert set(reminders.tuples()) == {(shared.id, 60), (only_numer.id, 30)}
        assert await _all(session, Rating.score, Rating.user_id == me) == [5]
        assert await _all(session, Comment.content, Comment.user_id == me) == ["moved"]
        assert {event.creator_user_id for event in own} == {me}
        assert own[0].approved_by_user_id == me
        for column in (
            UserIdentity.user_id,
            AuditLog.actor_user_id,
            UserActivityLog.user_id,
        ):
            assert await _all(session, column, column == me) == [me]
        assert await _all(session, AuditLog.target_id) == [str(me)]
        actors = await session.scalars(
            select(ModerationLog.actor_user_id).where(
                ModerationLog.action == "approved"
            )
        )
        assert set(actors) == {me}
        assert (await session.get(User, other.id)).blocked_by_admin_id == me


@pytest.mark.anyio
async def test_friends_requests_and_privacy_are_joined(db_session, make_user):
    async with db_session() as session:
        low = await make_user(session, telegram_id=83010)
        telegram = await make_user(session, telegram_id=83011)
        numer = await _numer_user(make_user, session)
        high = await make_user(session, telegram_id=83012)
        asks = await make_user(session, telegram_id=83013)
        session.add_all(
            [
                Friendship(user_id=low.id, friend_user_id=telegram.id),
                Friendship(user_id=low.id, friend_user_id=numer.id),
                Friendship(user_id=telegram.id, friend_user_id=numer.id),
                Friendship(user_id=numer.id, friend_user_id=high.id),
                FriendRequest(
                    requester_id=telegram.id, recipient_id=asks.id, expires_at=SOON
                ),
                FriendRequest(
                    requester_id=asks.id, recipient_id=numer.id, expires_at=SOON
                ),
                FriendRequest(
                    requester_id=numer.id, recipient_id=low.id, expires_at=SOON
                ),
                FriendInvite(owner_id=numer.id, token_hash="f" * 64, expires_at=SOON),
                PrivacySettings(user_id=telegram.id, show_favorites_to_friends=True),
                PrivacySettings(user_id=numer.id, show_favorites_to_friends=False),
            ]
        )

        assert await _join(session, telegram, numer) is None

        me = telegram.id
        session.expire_all()
        for user in (low, high, asks):
            await session.refresh(user)
        pairs = await session.execute(
            select(Friendship.user_id, Friendship.friend_user_id)
        )
        assert set(pairs.tuples()) == {
            tuple(sorted((low.id, me))),
            tuple(sorted((high.id, me))),
        }
        requests = await session.execute(
            select(FriendRequest.requester_id, FriendRequest.recipient_id)
        )
        assert list(requests.tuples()) == [(me, asks.id)]
        assert await _all(session, FriendInvite.owner_id) == [me]
        privacy = (await session.scalars(select(PrivacySettings))).one()
        assert (privacy.user_id, privacy.show_favorites_to_friends) == (me, False)


@pytest.mark.anyio
@pytest.mark.parametrize("blocked_side", ["survivor", "absorbed"])
async def test_a_block_stays_and_a_role_does_not_move(
    db_session, make_user, blocked_side
):
    async with db_session() as session:
        telegram = await make_user(session, telegram_id=83020, is_verified=False)
        numer = await _numer_user(make_user, session, role="admin")
        blocked = telegram if blocked_side == "survivor" else numer
        blocked.is_blocked = True
        blocked.blocked_reason = "spam"

        assert await _join(session, telegram, numer) is None

        assert telegram.is_blocked is True
        assert telegram.blocked_reason == "spam"
        assert telegram.role == "user"


@pytest.mark.anyio
async def test_a_password_moves_with_its_email(db_session, make_user):
    async with db_session() as session:
        telegram = await make_user(
            session, telegram_id=83030, is_verified=False, email="typo@nu.edu.kz"
        )
        numer = await make_user(
            session, telegram_id=-7, email="a@nu.edu.kz", nickname="aruzhan"
        )
        numer.password_hash = "hash"
        session.add(
            EmailVerificationCode(
                user_id=telegram.id,
                email="typo@nu.edu.kz",
                code_hash="c" * 64,
                expires_at=SOON,
            )
        )

        assert await _join(session, telegram, numer) is None

        assert (telegram.email, telegram.nickname) == ("a@nu.edu.kz", "aruzhan")
        assert telegram.has_password
        left = await session.scalar(
            select(func.count()).select_from(EmailVerificationCode)
        )
        assert left == 0


@pytest.mark.anyio
@pytest.mark.parametrize("refusal", list(JoinRefusal)[:2])
async def test_a_refusal_changes_nothing(
    db_session, make_user, make_category, make_event, refusal
):
    async with db_session() as session:
        telegram = await make_user(session, telegram_id=83040, email="a@nu.edu.kz")
        numer = await make_user(session, telegram_id=-8, email="b@nu.edu.kz")
        if refusal is JoinRefusal.TWO_PASSWORDS:
            telegram.password_hash = numer.password_hash = "hash"
        else:
            session.add_all([_identity(telegram, "uid-a"), _identity(numer, "uid-b")])
        event = await make_event(session, numer, await make_category(session))

        assert await _join(session, telegram, numer) is refusal

        await session.refresh(event)
        assert event.creator_user_id == numer.id
        assert telegram.telegram_id == 83040
        assert await session.get(User, numer.id) is numer


@pytest.mark.anyio
async def test_going_reminders_and_the_role_come_along(
    db_session, make_user, make_category, make_event
):
    async with db_session() as session:
        telegram = await make_user(session, telegram_id=555)
        telegram.reminders_from = "telegram"
        numer = await _numer_user(make_user, session)
        numer.moderates_until = SOON
        category = await make_category(session)
        both, only_numer = [
            await make_event(
                session, telegram, category, title=title, status="approved"
            )
            for title in ("Both", "Only NUmer")
        ]
        session.add_all(
            [
                Favorite(user_id=telegram.id, event_id=both.id),
                Favorite(user_id=numer.id, event_id=both.id),
                Favorite(user_id=numer.id, event_id=only_numer.id),
                EventNotice(user_id=telegram.id, event_id=both.id, kind="moved"),
                EventNotice(user_id=numer.id, event_id=both.id, kind="cancelled"),
                EventNotice(user_id=numer.id, event_id=only_numer.id, kind="review"),
            ]
        )
        assert await _join(session, telegram, numer) is None

        mine = Favorite.user_id == telegram.id
        assert await _all(session, Favorite.event_id, mine) == [both.id, only_numer.id]
        assert await _all(session, EventNotice.kind) == ["moved", "review"]
        assert telegram.moderates_until == SOON
        reminded = await _all(session, Reminder.event_id)
        assert set(reminded) == {both.id, only_numer.id}
