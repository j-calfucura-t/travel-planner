"""Provider mock configuration, read from MOCK_* environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MOCK_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://travel:travel@localhost:5433/provider"
    # Comma-separated token:caller pairs. Booking visibility and idempotency are scoped per caller.
    tokens: str = "travel-demo-token:app"
    control_enabled: bool = False
    control_token: str = ""
    quote_validity_seconds: int = 900
    supplier_timeout_ms: int = 2000

    def callers_by_token(self) -> dict[str, str]:
        pairs = (item.strip().split(":", 1) for item in self.tokens.split(",") if item.strip())
        return {token: caller for token, caller in pairs}
