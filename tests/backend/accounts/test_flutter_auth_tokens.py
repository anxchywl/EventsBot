import asyncio
import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-at-least-32-bytes")

import jwt  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from numer_identity import FirebaseVerifier, KeysUnavailable  # noqa: E402
from numer_identity.testing import (  # noqa: E402
    StaticKeySource,
    hs256_token,
    make_test_keypair,
    sign_token,
    valid_claims,
)
from pydantic import SecretStr  # noqa: E402

from app.web import firebase_bridge  # noqa: E402

from app.web.flutter_auth import (  # noqa: E402
    FLUTTER_JWT_ALGORITHM,
    FLUTTER_JWT_AUDIENCE,
    FLUTTER_JWT_ISSUER,
    _flutter_jwt_secret,
    create_flutter_token,
    decode_flutter_token,
    is_admin,
    require_flutter_admin,
    require_flutter_user,
    role_of,
)
from app.web.routers.flutter_auth import (  # noqa: E402
    create_telegram_link,
    require_native_flutter_auth,
    session_profile,
)


def _run(coro):
    return asyncio.run(coro)


class TokenRoundtripTest(unittest.TestCase):
    def test_admin_user_encodes_admin_role(self):
        token = create_flutter_token(SimpleNamespace(id=1, role="admin"))
        payload = decode_flutter_token(token)
        self.assertEqual(payload["sub"], "1")
        self.assertEqual(payload["role"], "admin")

    def test_non_admin_roles_downgraded_to_user(self):
        # any legacy/unknown role must never sign as admin
        for role in ("user", "moderator", "superuser", None):
            token = create_flutter_token(SimpleNamespace(id=2, role=role))
            self.assertEqual(decode_flutter_token(token)["role"], "user")


class TokenValidationTest(unittest.TestCase):
    def _payload(self, **overrides):
        now = datetime.now(timezone.utc)
        payload = {
            "iss": FLUTTER_JWT_ISSUER,
            "aud": FLUTTER_JWT_AUDIENCE,
            "sub": "5",
            "role": "user",
            "iat": now,
            "exp": now + timedelta(days=1),
        }
        payload.update(overrides)
        return payload

    def _sign(self, payload, key=None):
        return jwt.encode(
            payload, key or _flutter_jwt_secret(), algorithm=FLUTTER_JWT_ALGORITHM
        )

    def test_tampered_signature_rejected(self):
        forged = self._sign(self._payload(), key="different-test-secret-at-least-32b")
        with self.assertRaises(jwt.InvalidTokenError):
            decode_flutter_token(forged)

    def test_expired_token_rejected(self):
        expired = self._sign(
            self._payload(exp=datetime.now(timezone.utc) - timedelta(minutes=1))
        )
        with self.assertRaises(jwt.ExpiredSignatureError):
            decode_flutter_token(expired)

    def test_wrong_issuer_rejected(self):
        wrong = self._sign(self._payload(iss="some-other-issuer"))
        with self.assertRaises(jwt.InvalidIssuerError):
            decode_flutter_token(wrong)

    def test_wrong_audience_rejected(self):
        wrong = self._sign(self._payload(aud="some-other-audience"))
        with self.assertRaises(jwt.InvalidAudienceError):
            decode_flutter_token(wrong)

    def test_garbage_token_rejected(self):
        with self.assertRaises(jwt.InvalidTokenError):
            decode_flutter_token("not.a.jwt")


class RequireAdminTest(unittest.TestCase):
    def test_non_admin_forbidden(self):
        with self.assertRaises(HTTPException) as ctx:
            _run(require_flutter_admin(user=SimpleNamespace(role="user")))
        self.assertEqual(ctx.exception.status_code, 403)

    def test_admin_allowed(self):
        admin = SimpleNamespace(role="admin")
        self.assertIs(_run(require_flutter_admin(user=admin)), admin)


class SessionProfileTest(unittest.TestCase):
    def test_returns_server_authoritative_profile_without_echoing_token(self):
        user = SimpleNamespace(
            id=7,
            role="admin",
            first_name="Coordinator",
            is_verified=True,
            telegram_id=-7,
        )

        profile = _run(session_profile(user=user))

        self.assertEqual(profile.user_id, 7)
        self.assertEqual(profile.role, "admin")
        self.assertEqual(profile.first_name, "Coordinator")
        self.assertTrue(profile.is_verified)
        self.assertFalse(profile.telegram_linked)
        self.assertIsNone(profile.telegram_name)
        self.assertNotIn("token", profile.model_dump())

    def test_reports_a_linked_telegram_account(self):
        user = SimpleNamespace(
            id=8,
            role="user",
            first_name="Student",
            username="student",
            is_verified=False,
            telegram_id=4242,
        )
        profile = _run(session_profile(user=user))
        self.assertTrue(profile.telegram_linked)
        self.assertEqual(profile.telegram_name, "@student")
        user.username = None
        self.assertEqual(_run(session_profile(user=user)).telegram_name, "Student")


class RequireUserTest(unittest.TestCase):
    def test_native_token_uses_database_role_not_role_claim(self):
        token = self._native_token(user_id=9, role="admin")
        user = SimpleNamespace(id=9, role="user", is_blocked=False)
        session = SimpleNamespace(get=AsyncMock(return_value=user))
        settings = self._native_settings()

        with (
            patch(
                "app.web.flutter_auth.try_firebase_user",
                AsyncMock(return_value=None),
            ),
            patch("app.web.flutter_auth.get_settings", return_value=settings),
        ):
            resolved = _run(
                require_flutter_user(
                    authorization=f"Bearer {token}",
                    session=session,
                )
            )

        self.assertIs(resolved, user)
        self.assertEqual(resolved.role, "user")

    def test_blocked_native_user_is_forbidden(self):
        token = self._native_token(user_id=9)
        user = SimpleNamespace(id=9, role="user", is_blocked=True)
        session = SimpleNamespace(get=AsyncMock(return_value=user))
        settings = self._native_settings()

        with (
            patch(
                "app.web.flutter_auth.try_firebase_user",
                AsyncMock(return_value=None),
            ),
            patch("app.web.flutter_auth.get_settings", return_value=settings),
        ):
            with self.assertRaises(HTTPException) as ctx:
                _run(
                    require_flutter_user(
                        authorization=f"Bearer {token}",
                        session=session,
                    )
                )

        self.assertEqual(ctx.exception.status_code, 403)

    def _native_token(self, *, user_id: int, role: str = "user") -> str:
        now = datetime.now(timezone.utc)
        return jwt.encode(
            {
                "iss": FLUTTER_JWT_ISSUER,
                "aud": FLUTTER_JWT_AUDIENCE,
                "sub": str(user_id),
                "role": role,
                "iat": now,
                "exp": now + timedelta(days=1),
            },
            _flutter_jwt_secret(),
            algorithm=FLUTTER_JWT_ALGORITHM,
        )

    def _native_settings(self) -> SimpleNamespace:
        return SimpleNamespace(
            flutter_native_auth_enabled=True,
            session_secret=SecretStr(_flutter_jwt_secret()),
        )


class NativeAuthAvailabilityTest(unittest.TestCase):
    def test_native_login_is_hidden_when_disabled(self):
        with patch(
            "app.web.routers.flutter_auth.get_settings",
            return_value=SimpleNamespace(flutter_native_auth_enabled=False),
        ):
            with self.assertRaises(HTTPException) as ctx:
                require_native_flutter_auth()
        self.assertEqual(ctx.exception.status_code, 404)

    def test_native_login_can_be_enabled_for_debug_development(self):
        with patch(
            "app.web.routers.flutter_auth.get_settings",
            return_value=SimpleNamespace(flutter_native_auth_enabled=True),
        ):
            self.assertIsNone(require_native_flutter_auth())


PROJECT_ID = "numer-test"
PRIVATE_KEY, PUBLIC_KEY = make_test_keypair()


class _FailingKeySource:
    async def get(self, kid):
        raise KeysUnavailable("no keys")


class FirebaseBridgeTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, firebase_bridge, "verifier", None)
        firebase_bridge.verifier = FirebaseVerifier(
            project_id=PROJECT_ID,
            key_source=StaticKeySource({"test": PUBLIC_KEY}),
            require_verified_email=False,
        )
        self.user = SimpleNamespace(id=3, role="user", is_blocked=False)
        self.resolve = AsyncMock(return_value=self.user)
        patcher = patch("app.web.firebase_bridge.resolve_firebase_user", self.resolve)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _claims(self, **overrides):
        return valid_claims(PROJECT_ID, "firebase-uid-1", time.time(), **overrides)

    def _try(self, token):
        return _run(firebase_bridge.try_firebase_user(f"Bearer {token}", object()))

    def test_valid_token_resolves_user(self):
        token = sign_token(self._claims(numer_roles=["events:admin"]), PRIVATE_KEY)
        self.assertIs(self._try(token), self.user)
        claims = self.resolve.await_args.args[1]
        self.assertEqual(claims.uid, "firebase-uid-1")
        self.assertIn("events:admin", claims.roles)

    def test_expired_token_is_not_a_firebase_user(self):
        expired = self._claims(exp=int(time.time()) - 3600)
        self.assertIsNone(self._try(sign_token(expired, PRIVATE_KEY)))
        self.resolve.assert_not_awaited()

    def test_wrong_audience_is_not_a_firebase_user(self):
        token = sign_token(self._claims(aud="other-project"), PRIVATE_KEY)
        self.assertIsNone(self._try(token))
        self.resolve.assert_not_awaited()

    def test_wrong_issuer_is_not_a_firebase_user(self):
        issuer = "https://securetoken.google.com/other-project"
        token = sign_token(self._claims(iss=issuer), PRIVATE_KEY)
        self.assertIsNone(self._try(token))
        self.resolve.assert_not_awaited()

    def test_hs256_token_is_not_a_firebase_user(self):
        token = hs256_token(self._claims(), b"s" * 32)
        self.assertIsNone(self._try(token))
        self.resolve.assert_not_awaited()

    def test_unknown_kid_is_not_a_firebase_user(self):
        token = sign_token(self._claims(), PRIVATE_KEY, kid="rotated")
        self.assertIsNone(self._try(token))
        self.resolve.assert_not_awaited()

    def test_missing_header_is_not_a_firebase_user(self):
        result = _run(firebase_bridge.try_firebase_user(None, object()))
        self.assertIsNone(result)

    def test_unavailable_keys_answer_503(self):
        firebase_bridge.verifier = FirebaseVerifier(
            project_id=PROJECT_ID, key_source=_FailingKeySource()
        )
        with self.assertRaises(HTTPException) as ctx:
            self._try(sign_token(self._claims(), PRIVATE_KEY))
        self.assertEqual(ctx.exception.status_code, 503)

    def test_blocked_user_is_forbidden_without_native_fallback(self):
        self.user.is_blocked = True
        token = sign_token(self._claims(), PRIVATE_KEY)
        session = SimpleNamespace(get=AsyncMock(), commit=AsyncMock())
        settings = SimpleNamespace(
            flutter_native_auth_enabled=True,
            session_secret=SecretStr(_flutter_jwt_secret()),
        )
        with patch("app.web.flutter_auth.get_settings", return_value=settings):
            with self.assertRaises(HTTPException) as ctx:
                _run(
                    require_flutter_user(
                        authorization=f"Bearer {token}", session=session
                    )
                )
        self.assertEqual(ctx.exception.status_code, 403)
        session.get.assert_not_awaited()
        session.commit.assert_not_awaited()

    def test_disabled_bridge_returns_none(self):
        firebase_bridge.verifier = None
        token = sign_token(self._claims(), PRIVATE_KEY)
        self.assertIsNone(self._try(token))
        self.resolve.assert_not_awaited()


class EffectiveRoleTest(unittest.TestCase):
    def test_effective_role_overrides_stored_admin(self):
        user = SimpleNamespace(role="admin", effective_role="user")
        self.assertFalse(is_admin(user))
        self.assertEqual(role_of(user), "user")

    def test_effective_admin_overrides_stored_user(self):
        user = SimpleNamespace(role="user", effective_role="admin")
        self.assertTrue(is_admin(user))
        self.assertEqual(role_of(user), "admin")

    def test_stored_role_applies_without_effective_role(self):
        self.assertTrue(is_admin(SimpleNamespace(role="admin")))
        self.assertEqual(role_of(SimpleNamespace(role="moderator")), "user")

    def test_admin_route_uses_effective_role(self):
        user = SimpleNamespace(role="admin", effective_role="user")
        with self.assertRaises(HTTPException) as ctx:
            _run(require_flutter_admin(user=user))
        self.assertEqual(ctx.exception.status_code, 403)


class TelegramLinkEndpointTest(unittest.TestCase):
    def setUp(self):
        self.redis = SimpleNamespace(set=AsyncMock(return_value=True))
        for patcher in (
            patch("app.web.routers.flutter_auth.get_redis", return_value=self.redis),
            patch(
                "app.web.routers.flutter_auth.get_bot_username",
                AsyncMock(return_value="events_test_bot"),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _bridged(self, telegram_id=-3, email="aruzhan@nu.edu.kz"):
        claims = valid_claims(
            PROJECT_ID, "firebase-uid-1", time.time(), email=email, name="Aruzhan"
        )
        verified = _run(
            FirebaseVerifier(
                project_id=PROJECT_ID,
                key_source=StaticKeySource({"test": PUBLIC_KEY}),
                require_verified_email=False,
            ).verify(sign_token(claims, PRIVATE_KEY))
        )
        return SimpleNamespace(id=3, telegram_id=telegram_id, firebase_claims=verified)

    def _status(self, user):
        with self.assertRaises(HTTPException) as ctx:
            _run(create_telegram_link(user=user))
        return ctx.exception

    def test_native_flutter_token_is_forbidden(self):
        error = self._status(SimpleNamespace(id=9, telegram_id=-9))
        self.assertEqual(error.status_code, 403)
        self.assertEqual(error.detail, "Firebase session required")
        self.redis.set.assert_not_awaited()

    def test_linked_user_is_a_conflict(self):
        error = self._status(self._bridged(telegram_id=4242))
        self.assertEqual(error.status_code, 409)
        self.assertEqual(error.detail, "Telegram already linked")
        self.redis.set.assert_not_awaited()

    def test_missing_bot_username_is_unavailable(self):
        with patch(
            "app.web.routers.flutter_auth.get_bot_username",
            AsyncMock(return_value=None),
        ):
            error = self._status(self._bridged())
        self.assertEqual(error.status_code, 503)
        self.redis.set.assert_not_awaited()

    def test_bridged_user_gets_a_bot_deep_link(self):
        response = _run(create_telegram_link(user=self._bridged()))

        self.assertTrue(
            response.url.startswith("https://t.me/events_test_bot?start=link_")
        )
        self.assertEqual(response.expires_in, 600)
        code = response.url.rpartition("start=link_")[2]
        key, value = self.redis.set.await_args.args
        self.assertEqual(key, f"telegram_link:{code}")
        self.assertEqual(
            json.loads(value),
            {
                "issuer": f"https://securetoken.google.com/{PROJECT_ID}",
                "subject": "firebase-uid-1",
                "email": "aruzhan@nu.edu.kz",
                "name": "Aruzhan",
            },
        )
        self.assertEqual(self.redis.set.await_args.kwargs, {"ex": 600, "nx": True})


if __name__ == "__main__":
    unittest.main()
