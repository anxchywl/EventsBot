import unittest

import pytest

from app.config import Settings


# pydantic-settings matches init kwargs by their env-var alias
def _settings(**overrides):
    base = {"BOT_TOKEN": "123456:test-token"}
    base.update(overrides)
    return Settings(**base)


class FirebaseGuardTest(unittest.TestCase):
    def test_firebase_is_disabled_by_default(self):
        settings = _settings()
        self.assertFalse(settings.firebase_auth_enabled)
        self.assertIsNone(settings.firebase_project_id)

    def test_enabled_without_project_id_is_rejected(self):
        with pytest.raises(ValueError, match="FIREBASE_PROJECT_ID"):
            _settings(FIREBASE_AUTH_ENABLED=True)

    def test_enabled_with_blank_project_id_is_rejected(self):
        with pytest.raises(ValueError, match="FIREBASE_PROJECT_ID"):
            _settings(FIREBASE_AUTH_ENABLED=True, FIREBASE_PROJECT_ID="  ")

    def test_enabled_with_project_id_is_accepted(self):
        settings = _settings(
            FIREBASE_AUTH_ENABLED=True, FIREBASE_PROJECT_ID="numer-test"
        )
        self.assertTrue(settings.firebase_auth_enabled)
        self.assertEqual(settings.firebase_roles_claim, "numer_roles")
        self.assertEqual(settings.firebase_admin_role, "events:admin")
        self.assertEqual(settings.firebase_verified_email_domain, "nu.edu.kz")


class FlutterDevelopmentGuardTest(unittest.TestCase):
    def test_native_auth_is_disabled_by_default(self):
        self.assertFalse(_settings().flutter_native_auth_enabled)

    def test_native_auth_requires_debug_runtime(self):
        with pytest.raises(ValueError, match="development access"):
            _settings(FLUTTER_NATIVE_AUTH_ENABLED=True, LOG_LEVEL="INFO")

    def test_dev_cors_requires_debug_runtime(self):
        with pytest.raises(ValueError, match="development access"):
            _settings(FLUTTER_DEV_CORS=True, LOG_LEVEL="INFO")

    def test_dev_docs_require_debug_runtime(self):
        with pytest.raises(ValueError, match="development access"):
            _settings(FLUTTER_DEV_DOCS=True, LOG_LEVEL="INFO")

    def test_native_auth_can_be_enabled_for_development(self):
        settings = _settings(
            FLUTTER_NATIVE_AUTH_ENABLED=True,
            LOG_LEVEL="DEBUG",
        )
        self.assertTrue(settings.flutter_native_auth_enabled)


if __name__ == "__main__":
    unittest.main()
