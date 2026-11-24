from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import app.models  # noqa: F401
from app.config import get_settings
from app.db.redis import close_media_redis, close_redis, get_redis
from app.web.firebase_bridge import start_firebase_bridge, stop_firebase_bridge
from app.web.telegram import close_web_bot
from app.db.session import get_session
from app.web.auth import (
    create_session_token,
    effective_web_role,
    get_real_ip,
    upsert_miniapp_user,
    verify_init_data,
    verify_session_token,
)
from app.web.routers import (
    account_events_router,
    events_router,
    favorites_router,
    friends_router,
    media_router,
    reminders_router,
    sharing_router,
    auth_router,
    ratings_router,
    admin_router,
    flutter_auth_router,
    flutter_events_router,
    flutter_going_router,
    flutter_analytics_router,
    telegram_group_router,
)
from app.web.schemas import AuthRequest, AuthResponse


logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parents[3] / "frontend" / "static"


# open and close shared web resources around app lifetime
@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.web.sync_listener import start_event_cache_invalidation_listener

    app.state.event_cache_listener_task = start_event_cache_invalidation_listener()
    await start_firebase_bridge(get_settings())
    yield
    await stop_firebase_bridge()
    task = getattr(app.state, "event_cache_listener_task", None)
    if task:
        task.cancel()
    await close_redis()
    await close_media_redis()
    await close_web_bot()


# read settings before app construction so docs can be enabled for development
_settings = get_settings()

web_app = FastAPI(
    title="Events Bot Mini App",
    lifespan=lifespan,
    # docs disabled in production, enabled when FLUTTER_DEV_DOCS is set
    docs_url="/documentation" if _settings.flutter_dev_docs else None,
    redoc_url=None,  # disable redoc in production
    openapi_url="/openapi.json" if _settings.flutter_dev_docs else None,
)

web_app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
web_app.include_router(events_router)
web_app.include_router(favorites_router)
web_app.include_router(friends_router)
web_app.include_router(reminders_router)
web_app.include_router(sharing_router)
web_app.include_router(media_router)
web_app.include_router(auth_router)
web_app.include_router(ratings_router)
web_app.include_router(admin_router)
web_app.include_router(flutter_auth_router)
web_app.include_router(flutter_events_router)
web_app.include_router(flutter_going_router)
web_app.include_router(flutter_analytics_router)
web_app.include_router(account_events_router)
web_app.include_router(telegram_group_router)


@web_app.exception_handler(PoolTimeout)
async def database_busy(request: Request, exc: PoolTimeout) -> JSONResponse:
    logger.warning("database_busy")
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Service temporarily unavailable."},
        headers={"Retry-After": "5"},
    )


def _is_cover(path: str) -> bool:
    return path.startswith("/api/events/") and path.endswith("/cover")


# protect auth and realtime endpoints from burst traffic
@web_app.middleware("http")
async def rate_limit(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    if (
        request.url.path in {"/api/flutter/auth/login", "/api/flutter/auth/register"}
        and not _settings.flutter_native_auth_enabled
    ):
        return await call_next(request)

    auth_header = request.headers.get("authorization")
    key = get_real_ip(request)
    if auth_header and auth_header.startswith("Bearer "):
        try:
            miniapp_user = verify_session_token(
                auth_header.removeprefix("Bearer ").strip()
            )
            key = f"user:{miniapp_user.id}"
        except Exception:
            key = f"bad-auth:{sha256(auth_header.encode()).hexdigest()[:16]}"

    path = request.url.path
    try:
        r = get_redis()

        # endpoint-specific limits
        if path == "/api/auth/session":
            await _rl(
                r,
                f"rate:ip:{key}:session",
                30,
                60,
                "Too many session requests. Try again later.",
            )
        elif path == "/api/auth/register":
            await _rl(
                r,
                f"rate:ip:{key}:register",
                5,
                900,
                "Too many registration attempts. Please try again in 15 minutes.",
            )
        elif path == "/api/auth/login":
            await _rl(
                r,
                f"rate:ip:{key}:login",
                5,
                900,
                "Too many login attempts. Please try again in 15 minutes.",
            )
        elif path == "/api/auth/resend":
            await _rl(
                r,
                f"rate:ip:{key}:resend",
                3,
                300,
                "Too many code resend requests. Please try again in 5 minutes.",
            )
        elif path == "/api/auth/verify":
            await _rl(
                r,
                f"rate:ip:{key}:verify",
                10,
                300,
                "Too many verification attempts. Please try again in 5 minutes.",
            )
        elif path.startswith("/api/auth/forgot-password/"):
            await _rl(
                r, f"rate:ip:{key}:fp", 10, 900, "Too many attempts. Try again later."
            )
        elif path == "/api/flutter/auth/login":
            await _rl(
                r,
                f"rate:ip:{key}:flutter-login",
                10,
                900,
                "Too many login attempts. Please try again in 15 minutes.",
            )
        elif path == "/api/flutter/auth/register":
            await _rl(
                r,
                f"rate:ip:{key}:flutter-register",
                5,
                900,
                "Too many registration attempts. Please try again in 15 minutes.",
            )
        elif path in {"/api/events/review-updates", "/api/events/updates"}:
            await _rl(
                r,
                f"rate:ip:{key}:sse",
                15,
                60,
                "Too many streaming connections. Try again later.",
            )

        # global burst guard (skip the session exchange endpoint — it has its own auth,
        # and covers, which come without a token and have their own campus-sized limit)
        if path != "/api/auth/session" and not _is_cover(path):
            if key.startswith("user:"):
                burst = 180 if request.method not in {"GET", "HEAD", "OPTIONS"} else 600
            else:
                burst = 45 if request.method not in {"GET", "HEAD", "OPTIONS"} else 120
            await _rl(r, f"rate:global:{key}", burst, 60)

    except HTTPException as exc:
        headers = (
            {"Retry-After": str(exc.headers["Retry-After"])}
            if exc.headers and "Retry-After" in exc.headers
            else {}
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=headers,
        )
    except Exception:
        if path.startswith("/api/auth/") or path.startswith("/api/flutter/auth/"):
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"detail": "Service temporarily unavailable."},
            )

    return await call_next(request)


class RequestBodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = 150_000
        if scope["path"] == "/api/flutter/events/cover":
            limit = _settings.media_max_upload_bytes + 16_384

        body: bytearray | None = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                response = JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={"detail": "Request body too large"},
                )
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        async def replay_body() -> Message:
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body = None
            return message

        await self.app(scope, replay_body, send)


web_app.add_middleware(RequestBodyLimit)

_cors_origins = ["https://web.telegram.org", "https://k.snek.sh"]
if _settings.flutter_dev_cors:
    _cors_origins += ["http://localhost:*", "http://10.0.2.2:*"]

web_app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Telegram-Init-Data",
        "X-Language",
        "X-Theme",
    ],
)


@web_app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Strict-Transport-Security"] = (
        "max-age=31536000; includeSubDomains"
    )
    response.headers["Content-Security-Policy"] = (
        "frame-ancestors https://*.telegram.org https://*.telegram.me;"
    )
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    # versioned asset urls can be cached for a year
    if (
        request.url.path.startswith("/static/")
        and response.status_code != status.HTTP_413_CONTENT_TOO_LARGE
    ):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"

    return response


async def _rl(
    r, key: str, limit: int, window: int, detail: str = "Too many requests."
) -> None:
    pipe = r.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, window, nx=True)
    pipe.ttl(key)
    results = await pipe.execute()
    if results[2] < 0:
        await r.expire(key, window)
    if results[0] > limit:
        import logging

        logging.getLogger(__name__).warning(
            "rate_limit_exceeded key=%s limit=%d window=%d", key, limit, window
        )
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail,
            headers={"Retry-After": str(window)},
        )


# expose a minimal liveness probe. Deliberately dependency-free: liveness must
# not flap when Postgres/Redis briefly hiccup (that is what readiness is for).
@web_app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# readiness probe: verifies the process can actually serve traffic by reaching
# Postgres and Redis. Returns 503 (not 500) when a dependency is down so a load
# balancer / monitor can drain this instance without tripping error alerting.
@web_app.get("/health/ready")
async def health_ready(
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    from sqlalchemy import text

    checks: dict[str, str] = {}
    ok = True
    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
        ok = False
    try:
        await get_redis().ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "error"
        ok = False

    return JSONResponse(
        status_code=status.HTTP_200_OK if ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "ready" if ok else "degraded", "checks": checks},
    )


# avoid noisy favicon 404s
@web_app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "images" / "default-banner.jpg")


# exchange telegram init data for a signed session
@web_app.post("/api/auth/session", response_model=AuthResponse)
async def create_session(
    payload: AuthRequest,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    miniapp_user = verify_init_data(payload.init_data)
    user = await upsert_miniapp_user(session, miniapp_user)
    await session.commit()
    return AuthResponse(
        token=create_session_token(miniapp_user),
        user={
            "id": user.telegram_id,
            "username": user.username,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
            "nickname": user.nickname,
            "is_verified": user.is_verified,
            "role": effective_web_role(user, miniapp_user.id),
            "is_blocked": user.is_blocked,
            "blocked_reason": user.blocked_reason,
        },
    )


# serve the mini app shell
@web_app.get("/")
async def index() -> FileResponse:
    return _index_response()


# serve the app shell for event deep links
@web_app.get("/events/{public_token}")
async def event_page(public_token: str) -> FileResponse:
    return _index_response()


# serve the app shell for friend invite links
@web_app.get("/friends/invite/{token}")
async def friend_invite_page(token: str) -> FileResponse:
    return _index_response()


# disable caching for the html app shell
def _index_response() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )
