from __future__ import annotations

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from fastapi import Response

from app.config import get_settings

SESSION_COOKIE_NAME = "imdbsurfer_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 14  # 14 days


def _get_serializer() -> URLSafeTimedSerializer:
    settings = get_settings()
    return URLSafeTimedSerializer(settings.secret_key, salt="imdbsurfer-session-v1")


def create_session_token(user_id: str) -> str:
    return _get_serializer().dumps({"uid": user_id})


def decode_session_token(token: str) -> str | None:
    try:
        payload = _get_serializer().loads(token, max_age=SESSION_MAX_AGE_SECONDS)
        uid = payload.get("uid")
        return str(uid) if uid else None
    except (BadSignature, SignatureExpired):
        return None


def set_session_cookie(response: Response, user_id: str) -> None:
    settings = get_settings()
    token = create_session_token(user_id)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
