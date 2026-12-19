"""The frontend's API types are generated from a committed snapshot of the app's OpenAPI.
If the backend changes its API, this fails until the snapshot (and types) are regenerated."""

from pathlib import Path

from app.openapi_export import SNAPSHOT, export_openapi

ROOT = Path(__file__).resolve().parents[2]


def test_frontend_types_match_the_app_api() -> None:
    snapshot = ROOT / SNAPSHOT
    assert snapshot.exists(), f"{SNAPSHOT} missing: run `make openapi`"
    assert snapshot.read_text() == export_openapi(), (
        "The app's API changed: run `make openapi` and fix the frontend type errors."
    )


def test_snapshot_includes_the_routes_the_frontend_uses() -> None:
    paths = (ROOT / SNAPSHOT).read_text()
    for path in (
        "/api/auth/login",
        "/api/trips/{trip_id}/events",
        "/api/trips/{trip_id}/assistant",
    ):
        assert f'"{path}"' in paths
