from __future__ import annotations

import math
import threading
import time
from collections import deque
from urllib.parse import urlparse

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth.security import SESSION_COOKIE_NAME
from app.config import Settings, get_settings

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://image.tmdb.org https://*.googleusercontent.com; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self' https://accounts.google.com; "
    "frame-ancestors 'none'"
)

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str, limit: int, window_seconds: float) -> tuple[bool, int]:
        if limit <= 0 or window_seconds <= 0:
            return True, 0

        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._buckets.get(key)
            if dq is None:
                dq = deque()
                self._buckets[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, math.ceil(dq[0] + window_seconds - now))
                return False, retry_after
            dq.append(now)

            # Opportunistic cleanup to keep memory bounded
            if len(self._buckets) > 4096:
                stale_keys = [k for k, v in self._buckets.items() if not v or v[-1] <= cutoff]
                for k in stale_keys:
                    self._buckets.pop(k, None)

        return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def get_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def enforce_ranking_recalc_cooldown(user_id: str) -> None:
    """Prevents a single user from triggering repeated 50k-row ranking recalculations back-to-back."""
    cooldown = get_settings().ranking_recalc_cooldown_seconds
    if cooldown <= 0:
        return
    allowed, retry_after = rate_limiter.check(
        key=f"ranking_recalc:{user_id}",
        limit=1,
        window_seconds=float(cooldown),
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Aguarde {retry_after}s antes de recalcular o ranking novamente.",
            headers={"Retry-After": str(retry_after)},
        )


def _extract_origin(header_value: str | None) -> str | None:
    if not header_value:
        return None
    parsed = urlparse(header_value.strip())
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}".lower()
    return None


def _request_self_origin(request: Request) -> str | None:
    host = request.headers.get("host")
    if not host:
        return None
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip().lower()
    if proto not in ("http", "https"):
        proto = "https"
    return f"{proto}://{host}".lower()


class SecurityMiddleware(BaseHTTPMiddleware):
    """
    Applies mandatory OWASP defenses in one place:
    - IP sliding-window rate limiting on auth and internal cron endpoints (M6)
    - Explicit CSRF Origin/Referer/X-Requested-With check on cookie-authenticated mutations (M3)
    - Standard HTTP Security Headers + CSP + HSTS (M4)
    """

    async def dispatch(self, request: Request, call_next):
        settings: Settings = get_settings()
        path = request.url.path
        method = request.method.upper()

        # 1. Rate limiting on sensitive endpoints (skip CORS preflight)
        if method != "OPTIONS":
            client_ip = get_client_ip(request)
            if path.startswith("/api/auth/") and path != "/api/auth/me":
                allowed, retry_after = rate_limiter.check(
                    key=f"auth:{client_ip}",
                    limit=settings.auth_rate_limit_per_minute,
                    window_seconds=60.0,
                )
                if not allowed:
                    return self._apply_headers(
                        JSONResponse(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            content={"detail": "Muitas requisições de autenticação. Tente novamente em instantes."},
                            headers={"Retry-After": str(retry_after)},
                        ),
                        settings,
                        path,
                    )
            elif path.startswith("/api/internal/cron/"):
                allowed, retry_after = rate_limiter.check(
                    key=f"cron:{client_ip}",
                    limit=settings.cron_rate_limit_per_minute,
                    window_seconds=60.0,
                )
                if not allowed:
                    return self._apply_headers(
                        JSONResponse(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            content={"detail": "Limite de requisições atingido."},
                            headers={"Retry-After": str(retry_after)},
                        ),
                        settings,
                        path,
                    )

        # 2. CSRF protection for cookie-authenticated mutating API requests
        if (
            method in MUTATING_METHODS
            and path.startswith("/api/")
            and not path.startswith("/api/internal/cron/")
            and path != "/api/auth/dev-login"
            and request.cookies.get(SESSION_COOKIE_NAME)
        ):
            trusted = set(settings.allowed_origins)
            self_origin = _request_self_origin(request)
            if self_origin:
                trusted.add(self_origin)

            origin_hdr = request.headers.get("origin")
            referer_hdr = request.headers.get("referer")
            origin = _extract_origin(origin_hdr)
            referer_origin = _extract_origin(referer_hdr)

            csrf_ok = True
            if origin_hdr is not None:
                csrf_ok = origin is not None and origin in trusted
            elif referer_hdr is not None:
                csrf_ok = referer_origin is not None and referer_origin in trusted
            elif settings.cookie_secure:
                # In production, if both Origin and Referer are missing, require a custom header
                # (HTML form CSRF cannot set custom headers without CORS preflight)
                csrf_ok = request.headers.get("x-requested-with") == "XMLHttpRequest"

            if not csrf_ok:
                return self._apply_headers(
                    JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "Requisição bloqueada pela proteção CSRF (origem inválida)."},
                    ),
                    settings,
                    path,
                )

        response = await call_next(request)
        return self._apply_headers(response, settings, path)

    @staticmethod
    def _apply_headers(response, settings: Settings, path: str):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if settings.cookie_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        # Skip strict CSP only for Swagger/ReDoc UI when explicitly enabled in dev
        if not (settings.enable_api_docs and path in ("/docs", "/redoc")):
            response.headers.setdefault("Content-Security-Policy", CSP_POLICY)
        return response
