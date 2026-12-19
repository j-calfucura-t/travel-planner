"""Application configuration from environment variables (documented in .env.example)."""

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_", env_file=".env", extra="ignore", populate_by_name=True
    )

    database_url: str = "postgresql+psycopg://travel:travel@localhost:5433/app"
    session_secret: str = ""
    session_max_age_seconds: int = 12 * 60 * 60
    cookie_secure: bool = False  # true behind HTTPS
    dev_login_enabled: bool = False

    provider_base_url: str = Field(
        default="http://localhost:4010/v1",
        validation_alias=AliasChoices("provider_base_url", "PROVIDER_BASE_URL"),
    )
    provider_token: str = Field(
        default="", validation_alias=AliasChoices("provider_token", "PROVIDER_TOKEN")
    )
    provider_connect_timeout_seconds: float = Field(
        default=2.0,
        validation_alias=AliasChoices(
            "provider_connect_timeout_seconds", "PROVIDER_CONNECT_TIMEOUT_SECONDS"
        ),
    )
    provider_read_timeout_seconds: float = Field(
        default=5.0,
        validation_alias=AliasChoices(
            "provider_read_timeout_seconds", "PROVIDER_READ_TIMEOUT_SECONDS"
        ),
    )

    @model_validator(mode="after")
    def _require_secrets(self) -> "Settings":
        if not self.session_secret:
            raise ValueError("APP_SESSION_SECRET must be set")
        if not self.provider_token:
            raise ValueError("PROVIDER_TOKEN must be set")
        return self
