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
            FIREBASE_AUTH_ENABLED=True,
            FIREBASE_PROJECT_ID="numer-test",
            ACCOUNT_EVENTS_SECRET="account-events-test-secret",
        )
        self.assertTrue(settings.firebase_auth_enabled)
        self.assertEqual(settings.firebase_roles_claim, "numer_roles")
        self.assertEqual(settings.firebase_admin_role, "events:admin")
        self.assertEqual(settings.firebase_verified_email_domain, "nu.edu.kz")


class AccountEventsSecretGuardTest(unittest.TestCase):
    def test_secret_is_unset_by_default(self):
        self.assertIsNone(_settings().account_events_secret)

    def test_enabled_without_secret_is_rejected(self):
        with pytest.raises(ValueError, match="ACCOUNT_EVENTS_SECRET"):
            _settings(FIREBASE_AUTH_ENABLED=True, FIREBASE_PROJECT_ID="numer-test")

    def test_enabled_with_blank_secret_is_rejected(self):
        with pytest.raises(ValueError, match="ACCOUNT_EVENTS_SECRET"):
            _settings(
                FIREBASE_AUTH_ENABLED=True,
                FIREBASE_PROJECT_ID="numer-test",
                ACCOUNT_EVENTS_SECRET=" ",
            )

    def test_secret_is_stripped_once(self):
        settings = _settings(ACCOUNT_EVENTS_SECRET="  shared-test-value\n")
        self.assertEqual(
            settings.account_events_secret.get_secret_value(), "shared-test-value"
        )

    def test_blank_secret_counts_as_unset(self):
        self.assertIsNone(_settings(ACCOUNT_EVENTS_SECRET=" \n").account_events_secret)

    def test_development_may_omit_secret(self):
        settings = _settings(
            FIREBASE_AUTH_ENABLED=True,
            FIREBASE_PROJECT_ID="numer-test",
            APP_ENV="development",
            LOG_LEVEL="INFO",
        )
        self.assertIsNone(settings.account_events_secret)


class FlutterDevelopmentGuardTest(unittest.TestCase):
    def test_native_auth_is_disabled_by_default(self):
        self.assertFalse(_settings().flutter_native_auth_enabled)

    def test_native_auth_requires_development(self):
        with pytest.raises(ValueError, match="development access"):
            _settings(FLUTTER_NATIVE_AUTH_ENABLED=True, LOG_LEVEL="DEBUG")

    def test_dev_cors_requires_development(self):
        with pytest.raises(ValueError, match="development access"):
            _settings(FLUTTER_DEV_CORS=True, LOG_LEVEL="DEBUG")

    def test_dev_docs_require_development(self):
        with pytest.raises(ValueError, match="development access"):
            _settings(FLUTTER_DEV_DOCS=True, LOG_LEVEL="DEBUG")

    def test_native_auth_can_be_enabled_for_development(self):
        settings = _settings(
            FLUTTER_NATIVE_AUTH_ENABLED=True,
            APP_ENV="development",
            LOG_LEVEL="INFO",
        )
        self.assertTrue(settings.flutter_native_auth_enabled)


@pytest.mark.parametrize("app_env", [None, "", "production", "developmnt"])
def test_debug_logging_cannot_disable_production_account_event_guard(
    monkeypatch, app_env
):
    monkeypatch.delenv("APP_ENV", raising=False)
    overrides = {} if app_env is None else {"APP_ENV": app_env}
    with pytest.raises(ValueError, match="ACCOUNT_EVENTS_SECRET"):
        _settings(
            LOG_LEVEL="DEBUG",
            FIREBASE_AUTH_ENABLED=True,
            FIREBASE_PROJECT_ID="numer-test",
            **overrides,
        )


def test_console_mail_requires_development():
    password = "smtp-test-password"
    with pytest.raises(ValueError, match="EMAIL_HOST") as exc:
        _settings(
            APP_ENV="production",
            EMAIL_HOST="console",
            LOG_LEVEL="DEBUG",
            EMAIL_PASSWORD=password,
        )
    assert password not in str(exc.value)
    assert (
        _settings(APP_ENV="development", EMAIL_HOST="console").email_host == "console"
    )


if __name__ == "__main__":
    unittest.main()
