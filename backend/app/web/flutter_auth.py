from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import get_session
from app.models.user import User
from app.services.catalog.review import remember_moderator
from app.web.errors import ApiError
from app.web.firebase_bridge import try_firebase_user, verified_email

FLUTTER_JWT_ALGORITHM = "HS256"
FLUTTER_JWT_ISSUER = "nu-events-flutter"
FLUTTER_JWT_AUDIENCE = "nu-events-flutter"
FLUTTER_TOKEN_TTL = timedelta(days=30)


# flutter tokens sign with the independent session secret, never the bot token
def _flutter_jwt_secret() -> str:
    settings = get_settings()
    if settings.session_secret is None:
        raise RuntimeError(
            "SESSION_SECRET must be set — do not leave flutter token signing unkeyed"
        )
    return settings.session_secret.get_secret_value()


# sign a long-lived flutter session token for one user
def create_flutter_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    role = role_of(user)
    payload = {
        "iss": FLUTTER_JWT_ISSUER,
        "aud": FLUTTER_JWT_AUDIENCE,
        "sub": str(user.id),
        "role": role,
        "iat": now,
        "exp": now + FLUTTER_TOKEN_TTL,
    }
    return jwt.encode(payload, _flutter_jwt_secret(), algorithm=FLUTTER_JWT_ALGORITHM)


# decode and validate a flutter token, returning the full payload
def decode_flutter_token(token: str) -> dict:
    return jwt.decode(
        token,
        _flutter_jwt_secret(),
        algorithms=[FLUTTER_JWT_ALGORITHM],
        issuer=FLUTTER_JWT_ISSUER,
        audience=FLUTTER_JWT_AUDIENCE,
    )


# firebase bridge first, then native tokens only in development
async def require_flutter_user(
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> User:
    bridged = await try_firebase_user(authorization, session)
    if bridged is not None:
        remember_moderator(bridged, is_admin(bridged))
        # persist first-sight provisioning and last_active before the endpoint runs
        await session.commit()
        return bridged

    if not get_settings().flutter_native_auth_enabled:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session")

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing authentication")

    token = authorization.removeprefix("Bearer ").strip()
    try:
        payload = decode_flutter_token(token)
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session") from exc

    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session")
    if user.is_blocked:
        raise ApiError(status.HTTP_403_FORBIDDEN, "suspended", "Account suspended")
    return user


# firebase users carry the token role, native users the stored one
def role_of(user: User) -> str:
    effective_role = getattr(user, "effective_role", None)
    if effective_role is not None:
        return "admin" if effective_role == "admin" else "user"
    return "admin" if user.role == "admin" else "user"


def is_admin(user: User) -> bool:
    return role_of(user) == "admin"


# restrict endpoints to admin flutter users
async def require_flutter_admin(
    user: User = Depends(require_flutter_user),
) -> User:
    if not is_admin(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
    return user


async def require_flutter_write_user(
    user: User = Depends(require_flutter_user),
) -> User:
    # native development accounts have no standalone email verification flow
    claims = getattr(user, "firebase_claims", None)
    if claims is not None and verified_email(claims) is None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "unverified", "Verified email required"
        )
    return user


async def require_flutter_write_admin(
    user: User = Depends(require_flutter_write_user),
) -> User:
    return await require_flutter_admin(user)
