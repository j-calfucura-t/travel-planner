"""Signed, timestamped session tokens (itsdangerous). Stateless: no server-side session store."""

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

SESSION_COOKIE = "tp_session"
_SALT = "tp-session-v1"


def sign_session(user_id: str, secret: str) -> str:
    return URLSafeTimedSerializer(secret, salt=_SALT).dumps({"uid": user_id})


def read_session(token: str, secret: str, max_age_seconds: int) -> str | None:
    """Return the user id, or None if the token is forged, malformed or expired."""
    try:
        data = URLSafeTimedSerializer(secret, salt=_SALT).loads(token, max_age=max_age_seconds)
    except (SignatureExpired, BadSignature):
        return None
    uid = data.get("uid") if isinstance(data, dict) else None
    return uid if isinstance(uid, str) else None
