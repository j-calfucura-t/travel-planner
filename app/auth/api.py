"""Dev "log in as" with seeded test identities (no production identity system; see PRD)."""

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.auth.deps import CurrentUser, SessionDep, SettingsDep
from app.auth.models import User
from app.auth.schemas import LoginIn, UserOut
from app.auth.service import SESSION_COOKIE, sign_session
from app.errors import not_found

router = APIRouter(prefix="/api/auth", tags=["auth"])
dev_login_router = APIRouter(prefix="/api/auth", tags=["auth"])


# Only with dev login: otherwise it would disclose every user to anonymous callers. A real
# deployment finds people to add through its identity provider instead.
@dev_login_router.get("/users")
def list_users(session: SessionDep) -> list[UserOut]:
    """Test identities, for the login picker and for adding trip members."""
    users = session.scalars(select(User).order_by(User.handle))
    return [UserOut.model_validate(u) for u in users]


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


@dev_login_router.post("/login")
def login(body: LoginIn, response: Response, session: SessionDep, settings: SettingsDep) -> UserOut:
    user = session.get(User, body.user_id)
    if user is None:
        raise not_found("User")
    response.set_cookie(
        SESSION_COOKIE,
        sign_session(str(user.id), settings.session_secret),
        max_age=settings.session_max_age_seconds,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )
    return UserOut.model_validate(user)
