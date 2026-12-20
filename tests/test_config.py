"""The app refuses to start with missing secrets instead of failing on first use, and refuses
demo-grade security settings unless it runs as a demo (dev login on)."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.config import Settings

STRONG = "x" * 32
# Production-like: no dev login, a long secret, secure cookies.
VALID: dict[str, Any] = {
    "session_secret": STRONG,
    "provider_token": "t",
    "cookie_secure": True,
    "_env_file": None,
}
# A demo (dev login on) may use the demo values from .env.example.
DEMO: dict[str, Any] = {
    "session_secret": "change-me-demo-only-secret",
    "provider_token": "t",
    "dev_login_enabled": True,
    "_env_file": None,
}


def test_valid_settings_load() -> None:
    assert Settings(**VALID).provider_token == "t"


def test_demo_settings_load_with_dev_login() -> None:
    assert Settings(**DEMO).dev_login_enabled is True


@pytest.mark.parametrize(
    ("field", "message"),
    [("session_secret", "APP_SESSION_SECRET"), ("provider_token", "PROVIDER_TOKEN")],
)
def test_missing_secret_refuses_to_start(field: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Settings(**{**VALID, field: ""})


@pytest.mark.parametrize(
    "secret",
    ["change-me-demo-only-secret", "test-session-secret", "x" * 31],
    ids=["demo value", "test value", "31 characters"],
)
def test_weak_session_secret_refuses_to_start_without_dev_login(secret: str) -> None:
    """Anyone who knows the secret can forge a session or MCP token for any user."""
    with pytest.raises(ValidationError, match="APP_SESSION_SECRET"):
        Settings(**{**VALID, "session_secret": secret})


def test_insecure_cookie_refuses_to_start_without_dev_login() -> None:
    with pytest.raises(ValidationError, match="APP_COOKIE_SECURE"):
        Settings(**{**VALID, "cookie_secure": False})


def test_startup_errors_do_not_print_secret_values() -> None:
    """A refused startup is logged; the error must not echo the other settings' values."""
    with pytest.raises(ValidationError) as refused:
        Settings(**{**VALID, "cookie_secure": False, "gemini_api_key": "gemini-key-value-xyz"})
    assert "gemini-key-value-xyz" not in str(refused.value)
    assert STRONG not in str(refused.value)
