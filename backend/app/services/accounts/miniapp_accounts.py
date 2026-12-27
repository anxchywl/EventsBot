from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import UserIdentity
from app.models.user import User
from app.services.accounts.account_join import (
    JoinRefusal,
    join_accounts,
    lock_identity,
    lock_telegram,
    lock_users,
    release_telegram,
)


async def _telegram_user_id(session: AsyncSession, telegram_id: int) -> int | None:
    return await session.scalar(select(User.id).where(User.telegram_id == telegram_id))


async def _lock_identities_of(session: AsyncSession, user_ids: list[int]) -> None:
    identities = await session.execute(
        select(UserIdentity.provider_issuer, UserIdentity.provider_subject)
        .where(UserIdentity.user_id.in_(user_ids))
        .order_by(UserIdentity.provider_issuer, UserIdentity.provider_subject)
    )
    for issuer, subject in identities.all():
        await lock_identity(session, issuer, subject)


# gives the account of a checked password to the telegram user who typed it
async def sign_in(
    session: AsyncSession, *, account_id: int, telegram_id: int
) -> JoinRefusal | None:
    known_id = await _telegram_user_id(session, telegram_id)
    await _lock_identities_of(
        session, [user_id for user_id in (account_id, known_id) if user_id is not None]
    )
    await lock_telegram(session, telegram_id)
    current_id = await _telegram_user_id(session, telegram_id)
    users = await lock_users(session, (account_id, current_id))
    account = users.get(account_id)
    if account is None:
        return JoinRefusal.ACCOUNT_CHANGED
    current = users.get(current_id) if current_id is not None else None
    if current is not None and current.id != account.id:
        if current.is_logged_out and current.has_password:
            # another account of the same person, it is left and not joined
            await release_telegram(session, current)
        else:
            refusal = await join_accounts(session, survivor=account, absorbed=current)
            if refusal is not None:
                return refusal
    account.telegram_id = telegram_id
    account.miniapp_logged_out_at = None
    await session.flush()
    return None


# a new registration never overwrites the account this telegram had before
async def leave_account(session: AsyncSession, telegram_id: int) -> None:
    await lock_telegram(session, telegram_id)
    current_id = await _telegram_user_id(session, telegram_id)
    current = (await lock_users(session, (current_id,))).get(current_id or 0)
    if current is not None and current.has_password:
        await release_telegram(session, current)
