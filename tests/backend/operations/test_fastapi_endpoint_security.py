import asyncio
import json
import os
import unittest
from types import SimpleNamespace
from urllib.parse import urlsplit
from unittest.mock import AsyncMock, patch

import httpx
import pytest

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("MINIAPP_SESSION_TTL_SECONDS", "86400")

from app.web.main import web_app  # noqa: E402
from app.web.flutter_auth import require_flutter_user  # noqa: E402
from app.web.realtime import (  # noqa: E402
    publish_miniapp_event,
    publish_review_deleted,
    subscribe_miniapp_events,
)


async def _asgi_request(
    method: str,
    target: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
    content_type: str = "application/json",
    chunks=None,
) -> tuple[int, bytes]:
    sent: list[dict] = []
    parsed = urlsplit(target)
    raw_headers = [
        (key.lower().encode(), value.encode()) for key, value in (headers or {}).items()
    ]
    if body:
        raw_headers.append((b"content-length", str(len(body)).encode()))
        raw_headers.append((b"content-type", content_type.encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": parsed.path,
        "raw_path": parsed.path.encode(),
        "query_string": parsed.query.encode(),
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    async def receive():
        if chunks is not None:
            return next(chunks)
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    await web_app(scope, receive, send)
    status_code = next(
        message["status"]
        for message in sent
        if message["type"] == "http.response.start"
    )
    response_body = b"".join(
        message.get("body", b"")
        for message in sent
        if message["type"] == "http.response.body"
    )
    return status_code, response_body


def test_body_limit_stops_reading_at_the_first_oversized_chunk():
    for method, path, limit in (
        ("POST", "/api/events", 150_000),
        ("POST", "/api/flutter/auth/login", 150_000),
        ("POST", "/internal/v1/account-events", 150_000),
        ("DELETE", "/api/flutter/events/42", 150_000),
        ("GET", "/", 150_000),
        ("POST", "/api/flutter/events/cover", 5_000_000 + 16_384),
    ):

        def chunks():
            yield {"type": "http.request", "body": b"x" * limit, "more_body": True}
            yield {"type": "http.request", "body": b"x", "more_body": True}
            raise AssertionError("body reading continued past the limit")

        status, body = asyncio.run(
            _asgi_request(
                method, path, chunks=chunks(), headers={"Content-Length": "1"}
            )
        )
        assert status == 413, (method, path)
        assert json.loads(body) == {"detail": "Request body too large"}


@pytest.mark.anyio
async def test_oversized_request_has_cors_and_security_headers():
    origin = "https://web.telegram.org"
    transport = httpx.ASGITransport(app=web_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/events", content=b"x" * 150_001, headers={"Origin": origin}
        )

    assert response.status_code == 413
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.headers["Access-Control-Allow-Credentials"] == "true"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors" in response.headers["Content-Security-Policy"]
    assert "max-age=31536000" in response.headers["Strict-Transport-Security"]
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_flutter_mutations_check_current_token_email_and_leave_reads_open():
    user = SimpleNamespace(
        id=7,
        role="admin",
        telegram_id=-7,
        first_name=None,
        is_verified=True,
        has_identity=True,
        firebase_claims=SimpleNamespace(
            email_verified=False, email="student@example.edu"
        ),
    )

    async def session_user():
        return user

    with (
        patch.dict(web_app.dependency_overrides, {require_flutter_user: session_user}),
        patch("app.web.main._rl", new_callable=AsyncMock),
    ):
        for verified, email in ((False, "student@example.edu"), (True, None)):
            user.firebase_claims.email_verified = verified
            user.firebase_claims.email = email
            for method, path in (
                ("POST", "/api/flutter/events"),
                ("POST", "/api/flutter/events/42/resubmit"),
                ("POST", "/api/flutter/events/42/cancel"),
                ("DELETE", "/api/flutter/events/42"),
                ("PATCH", "/api/flutter/events/42"),
                ("PATCH", "/api/flutter/events/42/status"),
                ("POST", "/api/flutter/events/cover"),
                ("POST", "/api/flutter/auth/telegram-link"),
            ):
                status, body = asyncio.run(_asgi_request(method, path, body=b"{}"))
                assert status == 403, (method, path, body)
                assert json.loads(body)["detail"] == "Verified email required"

        status, _ = asyncio.run(_asgi_request("GET", "/api/flutter/auth/session"))
        assert status == 200

        user.firebase_claims.email = "student@example.edu"
        status, _ = asyncio.run(
            _asgi_request("POST", "/api/flutter/events", body=b"{}")
        )
        assert status == 422
        user.role = "user"
        status, _ = asyncio.run(
            _asgi_request("PATCH", "/api/flutter/events/42/status", body=b"{}")
        )
        assert status == 403


class FastAPIEndpointSecurityTest(unittest.TestCase):
    def test_native_flutter_login_is_not_exposed_by_default(self):
        status_code, _body = asyncio.run(
            _asgi_request(
                "POST",
                "/api/flutter/auth/login",
                body=json.dumps(
                    {"email": "membertest@example.edu", "password": "password"}
                ).encode(),
            )
        )
        self.assertEqual(status_code, 404)

    def test_friends_endpoints_reject_missing_session(self):
        for path in (
            "/api/friends",
            "/api/friends/requests",
            "/api/friends/events/1/friends-going",
        ):
            status_code, _body = asyncio.run(_asgi_request("GET", path))
            self.assertEqual(status_code, 401, path)

    def test_reminders_endpoints_reject_missing_session(self):
        for method, path, body in (
            ("GET", "/api/reminders", b""),
            (
                "POST",
                "/api/events/event_123e4567-e89b-12d3-a456-426614174000/reminders",
                json.dumps({"offset_minutes": 30}).encode(),
            ),
        ):
            status_code, _body = asyncio.run(_asgi_request(method, path, body=body))
            self.assertEqual(status_code, 401, path)

    def test_favorites_endpoints_reject_missing_session(self):
        for method, path in (
            ("GET", "/api/favorites"),
            ("POST", "/api/events/event_123e4567-e89b-12d3-a456-426614174000/favorite"),
        ):
            status_code, _body = asyncio.run(_asgi_request(method, path))
            self.assertEqual(status_code, 401, path)

    def test_review_write_endpoints_reject_missing_session(self):
        status_code, _body = asyncio.run(
            _asgi_request(
                "POST",
                "/api/events/event_123e4567-e89b-12d3-a456-426614174000/reviews",
                body=json.dumps({"score": 5, "content": "Good"}).encode(),
            )
        )
        self.assertEqual(status_code, 401)

    def test_cover_upload_uses_media_body_limit(self):
        boundary = "----testboundary"
        body = (
            (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="cover.jpg"\r\n'
                "Content-Type: image/jpeg\r\n\r\n"
            ).encode()
            + b"\xff\xd8\xff"
            + b"x" * 200_000
            + f"\r\n--{boundary}--\r\n".encode()
        )

        status_code, _body = asyncio.run(
            _asgi_request(
                "POST",
                "/api/flutter/events/cover",
                body=body,
                content_type=f"multipart/form-data; boundary={boundary}",
            )
        )

        self.assertEqual(status_code, 401)

    def test_admin_endpoints_reject_missing_session(self):
        for path in (
            "/api/admin/users",
            "/api/admin/audit-logs",
            "/api/admin/connected-groups",
        ):
            status_code, _body = asyncio.run(_asgi_request("GET", path))
            self.assertEqual(status_code, 401, path)

    def test_public_event_sort_values_are_whitelisted(self):
        status_code, _body = asyncio.run(
            _asgi_request("GET", "/api/events?sort=created_at")
        )
        self.assertEqual(status_code, 422)

    def test_public_review_token_is_validated_before_lookup(self):
        status_code, _body = asyncio.run(
            _asgi_request("GET", "/api/events/not-a-token/reviews")
        )
        self.assertEqual(status_code, 404)

    def test_sse_update_ticket_is_required_and_bounded(self):
        status_code, _body = asyncio.run(_asgi_request("GET", "/api/events/updates"))
        self.assertEqual(status_code, 422)

        too_long = "a" * 4097
        status_code, _body = asyncio.run(
            _asgi_request("GET", f"/api/events/updates?ticket={too_long}")
        )
        self.assertEqual(status_code, 422)

    def test_review_deleted_realtime_event_does_not_expose_internal_ids(self):
        async def run_check():
            stream = subscribe_miniapp_events()
            pending = asyncio.create_task(anext(stream))
            await asyncio.sleep(0)
            await publish_review_deleted(
                {
                    "deleted": True,
                    "event_id": 10,
                    "event_token": "event_123e4567-e89b-12d3-a456-426614174000",
                    "target_user_id": 20,
                    "rating_ids": [30],
                    "comment_ids": [40],
                    "average_rating": 4.5,
                    "rating_count": 2,
                    "rating_distribution": {"5": 1},
                    "review_count": 1,
                    "deleted_at": "2026-06-07T00:00:00+00:00",
                }
            )
            message = await asyncio.wait_for(pending, timeout=1)
            await stream.aclose()
            return message

        message = asyncio.run(run_check())
        self.assertEqual(message["type"], "review_deleted")
        self.assertEqual(
            message["event_token"], "event_123e4567-e89b-12d3-a456-426614174000"
        )
        self.assertNotIn("event_id", message)
        self.assertNotIn("target_user_id", message)
        self.assertNotIn("rating_ids", message)
        self.assertNotIn("comment_ids", message)

    def test_realtime_target_ids_route_without_entering_the_payload(self):
        async def run_check():
            targeted_stream = subscribe_miniapp_events(7)
            other_stream = subscribe_miniapp_events(8)
            targeted = asyncio.create_task(anext(targeted_stream))
            other = asyncio.create_task(anext(other_stream))
            await asyncio.sleep(0)
            await publish_miniapp_event(
                "event_status_changed",
                {
                    "event_id": 42,
                    "status": "needs_changes",
                    "target_user_ids": [7],
                },
            )
            message = await asyncio.wait_for(targeted, timeout=1)
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(other, timeout=0.01)
            await targeted_stream.aclose()
            await other_stream.aclose()
            return message

        message = asyncio.run(run_check())
        self.assertEqual(message["event_id"], 42)
        self.assertNotIn("target_user_ids", message)


if __name__ == "__main__":
    unittest.main()
