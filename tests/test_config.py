"""The app refuses to start with missing secrets instead of failing on first use."""

import pytest
from pydantic import ValidationError

from app.config import Settings

VALID = {"session_secret": "s", "provider_token": "t", "_env_file": None}


def test_valid_settings_load() -> None:
    assert Settings(**VALID).provider_token == "t"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("field", "message"),
    [("session_secret", "APP_SESSION_SECRET"), ("provider_token", "PROVIDER_TOKEN")],
)
def test_missing_secret_refuses_to_start(field: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Settings(**{**VALID, field: ""})  # type: ignore[arg-type]
