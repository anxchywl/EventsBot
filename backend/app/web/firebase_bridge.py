from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from numer_identity import (
    FirebaseClaims,
    FirebaseVerifier,
    GoogleX509KeySource,
    KeysUnavailable,
    TokenInvalid,
    bearer_token,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models.account_event import ProcessedAccountEvent
from app.models.identity import UserIdentity
from app.models.user import User
from app.services.accounts.account_join import advisory_lock, lock_identity
from app.services.accounts.telegram_account_links import is_account_deleted
from app.web.errors import ApiError

NAME_MAX_LENGTH = 255
EMAIL_MAX_LENGTH = 255
# reads need no write each, the admin list shows the day only
ACTIVE_EVERY = timedelta(minutes=5)

verifier: FirebaseVerifier | None = None
key_source: GoogleX509KeySource | None = None


async def start_firebase_bridge(settings: Settings) -> None:
    global verifier, key_source
    if not settings.firebase_auth_enabled or not settings.firebase_project_id:
        return
    key_source = GoogleX509KeySource()
    verifier = FirebaseVerifier(
        project_id=settings.firebase_project_id,
        key_source=key_source,
        roles_claim=settings.firebase_roles_claim,
        # writes check the email claim after authentication so reads stay available
        require_verified_email=False,
    )


async def stop_firebase_bridge() -> None:
    global verifier, key_source
    if key_source is not None:
        await key_source.aclose()
    verifier = None
    key_source = None


def verified_email(claims: FirebaseClaims) -> str | None:
    if claims.email_verified is not True or not claims.email:
        return None
    email = claims.email.strip().lower()
    if not email or len(email) > EMAIL_MAX_LENGTH:
        return None
    return email


def _university_email(email: str | None, settings: Settings) -> str | None:
    if email is None:
        return None
    local, _, domain = email.rpartition("@")
    if not local or domain != settings.firebase_verified_email_domain.lower():
        return None
    return email


async def _find_by_identity(
    session: AsyncSession, claims: FirebaseClaims
) -> User | None:
    return await session.scalar(
        select(User)
        .join(UserIdentity, UserIdentity.user_id == User.id)
        .where(
            UserIdentity.provider_issuer == claims.issuer,
            UserIdentity.provider_subject == claims.uid,
        )
    )


def _add_identity(session: AsyncSession, user: User, claims: FirebaseClaims) -> None:
    user.has_identity = True
    session.add(
        UserIdentity(
            user_id=user.id,
            provider_issuer=claims.issuer,
            provider_subject=claims.uid,
        )
    )


async def _attach_by_email(
    session: AsyncSession, claims: FirebaseClaims, email: str
) -> User | None:
    await advisory_lock(session, f"firebase-email:{email}")
    owners = (
        await session.scalars(
            select(User)
            .where(
                User.telegram_id < 0,
                func.lower(User.email) == email,
                User.is_verified.is_(True),
            )
            .limit(2)
            .with_for_update()
        )
    ).all()
    if len(owners) != 1:
        return None
    owner = owners[0]
    if owner.numer_unlinked_at is not None:
        return None
    linked = await session.scalar(
        select(UserIdentity.id).where(
            UserIdentity.user_id == owner.id,
            UserIdentity.provider_issuer == claims.issuer,
        )
    )
    if linked is not None:
        return None
    _add_identity(session, owner, claims)
    return owner


async def _create_user(
    session: AsyncSession,
    claims: FirebaseClaims,
    email: str | None,
    university_email: str | None,
) -> User:
    if email is not None:
        owner_id = await session.scalar(
            select(User.id).where(func.lower(User.email) == email).limit(1)
        )
        if owner_id is not None:
            email = None
    first_name = " ".join((claims.name or "").split())[:NAME_MAX_LENGTH] or None
    # telegram_id is unique and required, so firebase-only users take the negated id
    user = User(
        telegram_id=0,
        role="user",
        first_name=first_name,
        email=email,
        is_verified=university_email is not None,
    )
    session.add(user)
    await session.flush()
    user.telegram_id = -user.id
    _add_identity(session, user, claims)
    return user


async def _recently_active(
    session: AsyncSession, claims: FirebaseClaims
) -> User | None:
    return await session.scalar(
        select(User)
        .join(UserIdentity, UserIdentity.user_id == User.id)
        .where(
            UserIdentity.provider_issuer == claims.issuer,
            UserIdentity.provider_subject == claims.uid,
            User.last_active_at > datetime.now(UTC) - ACTIVE_EVERY,
            ~select(ProcessedAccountEvent.id)
            .where(ProcessedAccountEvent.id == f"deleted_{claims.uid}")
            .exists(),
        )
    )


async def resolve_firebase_user(
    session: AsyncSession, claims: FirebaseClaims, settings: Settings
) -> User:
    user = await _recently_active(session, claims)
    if user is None:
        user = await _provision_user(session, claims, settings)
    # unmapped on purpose so the token role is never written to users.role
    setattr(
        user,
        "effective_role",
        "admin" if settings.firebase_admin_role in claims.roles else "user",
    )
    setattr(user, "firebase_claims", claims)
    return user


async def _provision_user(
    session: AsyncSession, claims: FirebaseClaims, settings: Settings
) -> User:
    await lock_identity(session, claims.issuer, claims.uid)
    if await is_account_deleted(session, claims.uid):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session")
    user = await _find_by_identity(session, claims)
    email = verified_email(claims)
    university_email = _university_email(email, settings)
    if user is None and university_email is not None:
        user = await _attach_by_email(session, claims, university_email)
    if user is None:
        user = await _create_user(session, claims, email, university_email)
    user.last_active_at = datetime.now(UTC)
    await session.flush()
    return user


async def try_firebase_user(
    authorization: str | None, session: AsyncSession
) -> User | None:
    if verifier is None:
        return None
    try:
        claims = await verifier.verify(bearer_token(authorization))
    except TokenInvalid:
        return None
    except KeysUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Identity service unavailable"
        ) from exc
    user = await resolve_firebase_user(session, claims, get_settings())
    if user.is_blocked:
        raise ApiError(status.HTTP_403_FORBIDDEN, "suspended", "Account suspended")
    return user
