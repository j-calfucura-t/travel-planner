"""Export the app's own OpenAPI (not the provider's) for the frontend's generated types.

`make openapi` writes the snapshot; tests/frontend/test_openapi_snapshot.py fails when stale."""

import json
import sys
from pathlib import Path

from app.config import Settings
from app.main import create_app

SNAPSHOT = "frontend/src/api/openapi.json"


def export_openapi() -> str:
    # Fixed settings so the schema does not depend on the caller's environment; dev login on,
    # because the frontend's login screen uses it. No database connection is made.
    settings = Settings(
        _env_file=None,
        session_secret="openapi-export",
        provider_token="openapi-export",
        dev_login_enabled=True,
        llm_provider="fake",
    )
    schema = create_app(settings).openapi()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else SNAPSHOT)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(export_openapi())
    print(f"wrote {target}")
