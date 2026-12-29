from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.redis import get_redis
from app.db.session import get_session
from app.models.user import User
from app.models.rating import Rating
from app.models.comment import Comment
from app.services.accounts.security import lock_nickname, validate_nickname_format
from app.services.accounts.telegram_account_links import (
    LINK_TTL_SECONDS,
    UnlinkOutcome,
    create_offer_url,
    linked_identity,
    unlink_telegram,
)
from app.services.social.friends import friend_ids
from app.web.realtime import publish_miniapp_event
from app.web.auth import (
    MiniAppUser,
    require_current_miniapp_user,
    require_verified_user,
    require_verified_user_allow_blocked,
)
from app.web.limiter import check_rate_limit
from app.web.schemas import (
    NicknameRequest,
    ProfileResponse,
    ProfileHistoryItem,
    ActionResponse,
    TelegramLinkResponse,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/numer-link")
async def create_numer_link(
    miniapp_user: MiniAppUser = Depends(require_current_miniapp_user),
) -> TelegramLinkResponse:
    url = await create_offer_url(get_redis(), miniapp_user.as_telegram_user())
    if url is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Link unavailable")
    return TelegramLinkResponse(url=url, expires_in=LINK_TTL_SECONDS)


@router.delete("/numer-link")
async def delete_numer_link(
    miniapp_user: MiniAppUser = Depends(require_current_miniapp_user),
    session: AsyncSession = Depends(get_session),
) -> ActionResponse:
    identity = await linked_identity(session, miniapp_user.id)
    if identity:
        outcome = await unlink_telegram(
            session,
            issuer=identity.provider_issuer,
            subject=identity.provider_subject,
            telegram_id=miniapp_user.id,
        )
        if outcome is UnlinkOutcome.BLOCKED:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Account suspended")
        await session.commit()
    return ActionResponse(message="Unlinked")


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(
    user: User = Depends(require_verified_user_allow_blocked),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    stmt = (
        select(User)
        .where(User.id == user.id)
        .options(
            selectinload(User.comments).selectinload(Comment.event),
            selectinload(User.ratings).selectinload(Rating.event),
        )
    )
    user_loaded = (await session.execute(stmt)).scalar_one()

    merged: dict[int, dict] = {}
    for r in user_loaded.ratings:
        if not r.event or r.event.status != "approved":
            continue
        merged[r.event_id] = {
            "event_token": r.event.public_token,
            "event_title": r.event.title,
            "rating_id": r.id,
            "score": r.score,
            "comment_id": None,
            "content": None,
            "created_at": r.created_at.isoformat(),
        }
    for c in user_loaded.comments:
        if not c.event or c.event.status != "approved":
            continue
        if c.event_id in merged:
            merged[c.event_id]["comment_id"] = c.id
            merged[c.event_id]["content"] = c.content
        else:
            merged[c.event_id] = {
                "event_token": c.event.public_token,
                "event_title": c.event.title,
                "rating_id": None,
                "score": None,
                "comment_id": c.id,
                "content": c.content,
                "created_at": c.created_at.isoformat(),
            }

    history = [
        ProfileHistoryItem(**val)
        for val in sorted(merged.values(), key=lambda x: x["created_at"], reverse=True)
    ]

    return ProfileResponse(
        email=(user.email or "") if user.has_identity else "",
        nickname=(user.nickname or "") if user.has_identity else "",
        is_verified=user.has_identity,
        is_blocked=user.is_blocked,
        blocked_reason=user.blocked_reason,
        history=history,
    )


@router.put("/profile/nickname", response_model=ActionResponse)
async def update_nickname(
    payload: NicknameRequest,
    user: User = Depends(require_verified_user),
    session: AsyncSession = Depends(get_session),
) -> ActionResponse:
    nickname = payload.nickname.strip()

    err = validate_nickname_format(nickname)
    if err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err)

    await check_rate_limit(f"rate:user:{user.telegram_id}:nickname", 5, 3600)
    await lock_nickname(session, nickname)
    stmt = select(User.id).where(User.nickname == nickname, User.id != user.id).limit(1)
    if await session.scalar(stmt) is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This nickname is already taken. Please choose another one.",
        )

    user.nickname = nickname
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This nickname is already taken. Please choose another one.",
        )
    await publish_miniapp_event(
        "friend_profile_changed",
        {
            "user_id": user.id,
            "nickname": user.nickname,
            "target_user_ids": list(await friend_ids(session, user.id)) + [user.id],
        },
    )
    return ActionResponse(ok=True, message="Nickname updated successfully.")
