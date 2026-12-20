"""Dev login with an HttpOnly signed session cookie, plus CSRF header on every mutation."""

import httpx
import itsdangerous.timed
import pytest
from fastapi.testclient import TestClient

from app.auth.service import sign_session
from app.config import Settings as AppSettings
from app.main import create_app
from tests.support.app_server import CSRF, HANDLES, SESSION_SECRET, UserClientFactory

pytestmark = pytest.mark.integration


def test_seeded_test_identities_are_listed(anon: httpx.Client) -> None:
    users = anon.get("/auth/users").json()
    assert sorted(u["handle"] for u in users) == sorted(HANDLES)
    assert all(set(u) == {"id", "handle", "display_name"} for u in users)


def test_login_sets_httponly_samesite_cookie(anon: httpx.Client, user_ids: dict[str, str]) -> None:
    response = anon.post("/auth/login", json={"user_id": user_ids["ana"]})

    assert response.status_code == 200, response.text
    assert response.json()["handle"] == "ana"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/" in cookie
    assert "max-age=43200" in cookie


def test_me_returns_the_logged_in_user(as_user: UserClientFactory) -> None:
    assert as_user("ben").get("/auth/me").json()["handle"] == "ben"


def test_me_requires_session(anon: httpx.Client) -> None:
    response = anon.get("/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_tampered_cookie_rejected(anon: httpx.Client, user_ids: dict[str, str]) -> None:
    anon.post("/auth/login", json={"user_id": user_ids["cai"]}).raise_for_status()
    token = anon.cookies["tp_session"]
    forged = sign_session(user_ids["ana"], "not-the-server-secret")

    for bad in (token[:-2] + "xx", forged):
        anon.cookies.set("tp_session", bad)
        assert anon.get("/auth/me").status_code == 401


def test_expired_session_rejected(
    anon: httpx.Client, user_ids: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as m:
        real_time = itsdangerous.timed.time.time
        m.setattr(itsdangerous.timed.time, "time", lambda: real_time() - 43201)
        stale = sign_session(user_ids["ana"], SESSION_SECRET)

    anon.cookies.set("tp_session", stale)
    assert anon.get("/auth/me").status_code == 401


def test_unknown_user_cannot_log_in(anon: httpx.Client) -> None:
    response = anon.post("/auth/login", json={"user_id": "00000000-0000-0000-0000-000000000000"})
    assert response.status_code == 404


@pytest.mark.parametrize("path", ["/auth/login", "/auth/logout"])
def test_mutation_without_csrf_header_rejected(app_url: str, path: str) -> None:
    response = httpx.post(f"{app_url}/api{path}", json={})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_HEADER_MISSING"


def test_logout_clears_session(as_user: UserClientFactory) -> None:
    client = as_user("ana")
    response = client.post("/auth/logout")

    assert response.status_code == 204
    assert "tp_session" not in client.cookies
    assert client.get("/auth/me").status_code == 401


def test_dev_login_disabled_returns_404(app_settings: AppSettings) -> None:
    app = create_app(app_settings.model_copy(update={"dev_login_enabled": False}))
    client = TestClient(app)  # no lifespan: routing only
    response = client.post("/api/auth/login", json={"user_id": "x"}, headers=CSRF)
    assert response.status_code == 404


def test_user_list_is_not_served_when_dev_login_is_disabled(app_settings: AppSettings) -> None:
    """The list exists for the "log in as" picker; without dev login it would only disclose
    every user to anonymous callers (security review F1)."""
    app = create_app(app_settings.model_copy(update={"dev_login_enabled": False}))
    client = TestClient(app)  # no lifespan: routing only
    assert client.get("/api/auth/users").status_code == 404
