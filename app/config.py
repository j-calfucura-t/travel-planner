"""Application configuration from environment variables (documented in .env.example)."""

from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Secrets published in this repository (.env.example, tests): never acceptable outside a demo.
KNOWN_DEMO_SECRETS = frozenset({"change-me-demo-only-secret", "test-session-secret"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,  # a refused startup is logged: never echo secret values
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

    # Booking reconciliation: checks back off from base to max seconds; an uncertain attempt
    # becomes `unresolved` after max_checks checks without an answer.
    booking_retry_base_seconds: float = 2.0
    booking_retry_max_seconds: float = 60.0
    booking_max_checks: int = 8
    worker_poll_seconds: float = 1.0

    # Documents: files live under documents_dir (a volume shared by worker and api). A failed
    # attempt is retried after retry_seconds, doubling, up to max_attempts; an attempt that
    # holds its lease longer than lease_seconds is presumed dead and tried again.
    documents_dir: str = "var/documents"
    document_max_attempts: int = 3
    document_retry_seconds: float = 5.0
    document_lease_seconds: float = 60.0
    document_check_seconds: float = 60.0  # how often the worker re-checks files on disk

    # MCP: the public URL of this app (named as token issuer in MCP auth metadata) and how long
    # an assistant's bearer token lives.
    public_url: str = "http://localhost:8000"
    mcp_token_seconds: int = 300
    mcp_url: str | None = None  # where the assistant reaches /mcp; default: public_url + /mcp/

    # Assistant: `fake` (deterministic, no key; the default) or `gemini` (needs GEMINI_API_KEY).
    llm_provider: Literal["fake", "gemini"] = "fake"
    gemini_api_key: str = Field(
        default="", validation_alias=AliasChoices("gemini_api_key", "GEMINI_API_KEY")
    )
    gemini_model: str = "gemini-3.5-flash-lite"
    assistant_max_steps: int = 6
    assistant_timeout_seconds: float = 60.0

    # Event streams (SSE): poll trip_events this often; send a heartbeat comment when idle;
    # end each stream after max_stream_seconds (the client resumes with Last-Event-ID).
    events_poll_seconds: float = 1.0
    events_heartbeat_seconds: float = 15.0
    events_max_stream_seconds: float = 300.0

    @property
    def booking_stale_after_seconds(self) -> float:
        """A `requesting` attempt older than this lost its caller (twice the HTTP timeout)."""
        return 2 * (self.provider_connect_timeout_seconds + self.provider_read_timeout_seconds)

    @model_validator(mode="after")
    def _require_secrets(self) -> "Settings":
        if not self.session_secret:
            raise ValueError("APP_SESSION_SECRET must be set")
        if not self.provider_token:
            raise ValueError("PROVIDER_TOKEN must be set")
        if self.llm_provider == "gemini" and not self.gemini_api_key:
            raise ValueError("GEMINI_API_KEY must be set when APP_LLM_PROVIDER=gemini")
        if not self.dev_login_enabled:  # not a demo: refuse demo-grade security settings
            if len(self.session_secret) < 32 or self.session_secret in KNOWN_DEMO_SECRETS:
                raise ValueError(
                    "APP_SESSION_SECRET must be a private value of at least 32 characters "
                    "unless APP_DEV_LOGIN_ENABLED=true (anyone who knows it can forge sessions)"
                )
            if not self.cookie_secure:
                raise ValueError(
                    "APP_COOKIE_SECURE must be true unless APP_DEV_LOGIN_ENABLED=true "
                    "(serve the app over HTTPS)"
                )
        return self
