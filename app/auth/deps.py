"""Request authentication (session cookie) and CSRF protection for mutations."""

import uuid
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.auth.models import User
from app.auth.service import SESSION_COOKIE, read_session
from app.config import Settings
from app.db import get_session
from app.errors import AppError

CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "travel-planner"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def require_csrf_header(request: Request) -> None:
    """Mutations need a custom header a cross-site form cannot send (plus SameSite=Strict)."""
    if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise AppError(
            403, "CSRF_HEADER_MISSING", f"Send the header X-Requested-With: {CSRF_VALUE}."
        )


SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def current_user(request: Request, session: SessionDep, settings: SettingsDep) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    uid = (
        read_session(token, settings.session_secret, settings.session_max_age_seconds)
        if token
        else None
    )
    user = None
    if uid is not None:
        try:
            user = session.get(User, uuid.UUID(uid))
        except ValueError:
            user = None
    if user is None:
        raise AppError(401, "NOT_AUTHENTICATED", "Log in to continue.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
