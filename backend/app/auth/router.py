from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import get_optional_user, require_admin, require_user
from app.auth.security import clear_session_cookie, set_session_cookie
from app.config import get_settings
from app.database import get_db
from app.models import User
from app.schemas import AuthStatusOut, DevLoginIn, UserOut, UserProfileUpdateIn, UserRoleUpdateIn
from app.seed import ensure_default_ranking_config

router = APIRouter(tags=["auth"])


def _build_oauth() -> OAuth:
    settings = get_settings()
    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )
    return oauth


def _upsert_authenticated_user(
    db: Session,
    *,
    email: str,
    google_sub: str | None = None,
    name: str | None = None,
    avatar_url: str | None = None,
) -> User:
    settings = get_settings()
    normalized_email = email.strip().lower()
    is_admin_email = normalized_email in settings.admin_email_set

    user: User | None = None
    if google_sub:
        user = db.scalar(select(User).where(User.google_sub == google_sub))
    if user is None:
        user = db.scalar(select(User).where(User.email == normalized_email))

    if user is None:
        user = User(
            email=normalized_email,
            google_sub=google_sub,
            name=name or normalized_email.split("@")[0],
            avatar_url=avatar_url,
            role="admin" if is_admin_email else "user",
            is_active=True,
        )
        db.add(user)
        db.flush()
    else:
        if google_sub and not user.google_sub:
            user.google_sub = google_sub
        if name:
            user.name = name
        if avatar_url:
            user.avatar_url = avatar_url
        if is_admin_email:
            user.role = "admin"

    ensure_default_ranking_config(db, user)
    db.commit()
    db.refresh(user)
    return user


@router.get("/api/auth/me", response_model=AuthStatusOut)
def get_auth_status(user: User | None = Depends(get_optional_user)):
    settings = get_settings()
    return AuthStatusOut(
        authenticated=user is not None,
        user=UserOut.model_validate(user) if user else None,
        google_oauth_enabled=settings.google_oauth_enabled,
        dev_auth_bypass=settings.dev_auth_bypass,
    )


@router.get("/api/auth/google/login")
async def google_login(request: Request):
    settings = get_settings()
    if not settings.google_oauth_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth não está configurado. Defina GOOGLE_CLIENT_ID e GOOGLE_CLIENT_SECRET no .env.",
        )
    oauth = _build_oauth()
    redirect_uri = f"{settings.app_base_url.rstrip('/')}/api/auth/google/callback"
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/api/auth/google/callback")
async def google_callback(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.google_oauth_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth não está configurado.",
        )

    oauth = _build_oauth()
    try:
        token = await oauth.google.authorize_access_token(request)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Falha na autenticação com Google: {exc}",
        ) from exc

    userinfo = token.get("userinfo")
    if not userinfo:
        userinfo = await oauth.google.userinfo(token=token)

    email = userinfo.get("email")
    email_verified = userinfo.get("email_verified", False)
    if not email or not email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A conta Google precisa ter um e-mail verificado.",
        )

    user = _upsert_authenticated_user(
        db,
        email=email,
        google_sub=userinfo.get("sub"),
        name=userinfo.get("name"),
        avatar_url=userinfo.get("picture"),
    )

    redirect = RedirectResponse(url=settings.frontend_url, status_code=status.HTTP_302_FOUND)
    set_session_cookie(redirect, user.id)
    return redirect


@router.post("/api/auth/dev-login", response_model=UserOut)
def dev_login(payload: DevLoginIn, response: Response, db: Session = Depends(get_db)):
    """Local development helper to sign in without Google Cloud credentials when DEV_AUTH_BYPASS=true."""
    settings = get_settings()
    if not settings.dev_auth_bypass:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Login de desenvolvimento está desativado.",
        )

    user = _upsert_authenticated_user(
        db,
        email=payload.email,
        name=payload.name,
    )
    set_session_cookie(response, user.id)
    return UserOut.model_validate(user)


@router.post("/api/auth/logout")
def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


_IANA_TZ_RE = re.compile(r"^(UTC|Etc/GMT[+-]?\d{1,2}|[A-Z][A-Za-z0-9_+-]+/[A-Z][A-Za-z0-9_+-]+(?:/[A-Z][A-Za-z0-9_+-]+)?)$")


def _validate_timezone(tz_name: str) -> str:
    cleaned = tz_name.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Fuso horário não pode ser vazio.",
        )
    try:
        ZoneInfo(cleaned)
        return cleaned
    except ZoneInfoNotFoundError:
        # On minimal Windows environments without the optional `tzdata` package,
        # ZoneInfo cannot load IANA zones other than local/UTC. Fall back to strict IANA pattern check.
        try:
            ZoneInfo("UTC")
            # tzdata IS installed, so the timezone genuinely does not exist
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Fuso horário IANA inválido: '{cleaned}'.",
            )
        except ZoneInfoNotFoundError:
            if not _IANA_TZ_RE.match(cleaned):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Fuso horário IANA inválido: '{cleaned}'.",
                )
            return cleaned


@router.put("/api/auth/profile", response_model=UserOut)
def update_my_profile(
    payload: UserProfileUpdateIn,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Atualiza preferências de perfil do usuário autenticado (ex.: fuso horário de exibição)."""
    user.timezone = _validate_timezone(payload.timezone)
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.get("/api/admin/users", response_model=list[UserOut])
def list_users(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    users = db.scalars(select(User).order_by(User.created_at.asc())).all()
    return [UserOut.model_validate(u) for u in users]


@router.patch("/api/admin/users/{user_id}/role", response_model=UserOut)
def update_user_role(
    user_id: str,
    payload: UserRoleUpdateIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == admin.id and payload.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Você não pode remover seu próprio acesso de administrador.",
        )

    target = db.scalar(select(User).where(User.id == user_id))
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuário não encontrado.")

    target.role = payload.role
    db.commit()
    db.refresh(target)
    return UserOut.model_validate(target)
