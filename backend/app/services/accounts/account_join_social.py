from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.friend import FriendRequest, Friendship, PrivacySettings
from app.services.social.friends import are_friends, canonical_pair


async def _join_friendships(session: AsyncSession, from_id: int, to_id: int) -> None:
    rows = await session.scalars(
        select(Friendship).where(
            or_(Friendship.user_id == from_id, Friendship.friend_user_id == from_id)
        )
    )
    for row in rows.all():
        other_id = row.friend_user_id if row.user_id == from_id else row.user_id
        if other_id == to_id or await are_friends(session, to_id, other_id):
            await session.delete(row)
            continue
        row.user_id, row.friend_user_id = canonical_pair(to_id, other_id)
    await session.flush()


async def _is_answered(
    session: AsyncSession, row: FriendRequest, one_id: int, other_id: int
) -> bool:
    if await are_friends(session, one_id, other_id):
        return True
    waiting = await session.scalar(
        select(FriendRequest.id)
        .where(
            FriendRequest.id != row.id,
            FriendRequest.status == "pending",
            FriendRequest.requester_id.in_((one_id, other_id)),
            FriendRequest.recipient_id.in_((one_id, other_id)),
        )
        .limit(1)
    )
    return waiting is not None


async def _join_requests(session: AsyncSession, from_id: int, to_id: int) -> None:
    rows = await session.scalars(
        select(FriendRequest).where(
            or_(
                FriendRequest.requester_id == from_id,
                FriendRequest.recipient_id == from_id,
            )
        )
    )
    for row in rows.all():
        requester_id = to_id if row.requester_id == from_id else row.requester_id
        recipient_id = to_id if row.recipient_id == from_id else row.recipient_id
        if requester_id == recipient_id or (
            row.status == "pending"
            and await _is_answered(session, row, requester_id, recipient_id)
        ):
            await session.delete(row)
            continue
        row.requester_id = requester_id
        row.recipient_id = recipient_id
        # the next row looks for this one in the database
        await session.flush()
    await session.flush()


async def _join_privacy(session: AsyncSession, from_id: int, to_id: int) -> None:
    rows = await session.scalars(
        select(PrivacySettings).where(PrivacySettings.user_id.in_((from_id, to_id)))
    )
    settings = {row.user_id: row for row in rows}
    absorbed = settings.get(from_id)
    if absorbed is None:
        return
    kept = settings.get(to_id)
    if kept is None:
        absorbed.user_id = to_id
    else:
        # what one side hid stays hidden
        for name in (
            "show_favorites_to_friends",
            "show_profile_to_friends",
            "allow_friend_requests",
        ):
            setattr(kept, name, getattr(kept, name) and getattr(absorbed, name))
        await session.delete(absorbed)
    await session.flush()


async def join_social(session: AsyncSession, *, from_id: int, to_id: int) -> None:
    await _join_friendships(session, from_id, to_id)
    await _join_requests(session, from_id, to_id)
    await _join_privacy(session, from_id, to_id)
