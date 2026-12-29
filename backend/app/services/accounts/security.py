import re
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services.accounts.account_join import advisory_lock


async def lock_nickname(session: AsyncSession, nickname: str) -> None:
    # generated suffixes and manual edits can compete for the same name
    await advisory_lock(session, f"nickname:{nickname[:3]}")


async def get_unique_nickname(session: AsyncSession, base: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_.]", "", base)[:20]
    if len(clean) < 3:
        clean = "user"

    prefix = clean[:18]
    await lock_nickname(session, clean)
    taken = set(
        await session.scalars(
            select(User.nickname).where(
                User.nickname.startswith(prefix, autoescape=True)
            )
        )
    )

    if clean not in taken:
        return clean
    for counter in range(1, 101):
        candidate = f"{prefix}{counter}"
        if candidate not in taken:
            return candidate
    return f"{clean[:12]}{secrets.token_hex(4)}"


def validate_nickname_format(nickname: str) -> str | None:
    if not nickname:
        return "Nickname cannot be empty"
    if nickname.strip() != nickname:
        return "Nickname cannot contain leading or trailing spaces"
    if len(nickname) < 3:
        return "Nickname must be at least 3 characters long"
    if len(nickname) > 24:
        return "Nickname must be at most 24 characters long"

    if re.search(r"[<>&\"'/`]", nickname):
        return "Nickname contains invalid characters"
    return None
