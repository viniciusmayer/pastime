from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import DEFAULT_INSECURE_SECRET_KEY, Settings, get_settings
from app.database import get_db
from app.jobs.base import sanitize_http_url, sanitize_log_text
from app.jobs.mdblist import MdbListExtractor
from app.jobs.runner import enqueue_source_run, execute_job_run
from app.jobs.trakt import TraktExtractor
from app.main import create_app
from app.models import DataSource, Title, TitleRating
from app.security_middleware import rate_limiter


def test_m1_sanitize_log_text_redacts_api_keys_and_tokens(db_session: Session, monkeypatch):
    raw = (
        "Client error '401 Unauthorized' for url "
        "'https://api.themoviedb.org/3/find/tt0111161?api_key=SECRET_TMDB_123&language=pt-BR' "
        "and https://mdblist.com/api/?apikey=SECRET_MDB_456&i=tt0111161"
    )
    cleaned = sanitize_log_text(raw)
    assert "SECRET_TMDB_123" not in cleaned
    assert "SECRET_MDB_456" not in cleaned
    assert "api_key=***REDACTED***" in cleaned
    assert "apikey=***REDACTED***" in cleaned

    # Also verify execute_job_run redacts leaked keys from exception messages
    source = db_session.scalar(select(DataSource).where(DataSource.code == "imdb"))
    assert source is not None

    def failing_run(_db, _cfg, _log):
        raise RuntimeError("HTTP 500 for https://www.omdbapi.com/?apikey=TOP_SECRET_OMDB&i=tt0111161")

    from app.jobs.registry import EXTRACTORS

    monkeypatch.setattr(EXTRACTORS["imdb"], "run", failing_run)
    run = enqueue_source_run(db_session, source, trigger_type="manual")
    finished = execute_job_run(run.id, db=db_session)
    assert finished is not None
    assert finished.status == "failed"
    assert "TOP_SECRET_OMDB" not in (finished.error_message or "")
    assert "TOP_SECRET_OMDB" not in (finished.log_output or "")
    assert "apikey=***REDACTED***" in (finished.error_message or "")


def test_m2_production_fail_fast_and_secure_defaults():
    # Default Settings must not enable dev_auth_bypass or API docs
    defaults = Settings(_env_file=None)
    assert defaults.dev_auth_bypass is False
    assert defaults.enable_api_docs is False

    # Production with dev_auth_bypass=True -> RuntimeError
    with pytest.raises(RuntimeError, match="DEV_AUTH_BYPASS"):
        Settings(
            _env_file=None,
            cookie_secure=True,
            dev_auth_bypass=True,
            secret_key="a" * 48,
        ).validate_production_security()

    # Production with default or short secret_key -> RuntimeError
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        Settings(
            _env_file=None,
            cookie_secure=True,
            dev_auth_bypass=False,
            secret_key=DEFAULT_INSECURE_SECRET_KEY,
        ).validate_production_security()

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        Settings(
            _env_file=None,
            cookie_secure=True,
            dev_auth_bypass=False,
            secret_key="short-secret",
        ).validate_production_security()

    # Valid production settings pass cleanly
    Settings(
        _env_file=None,
        cookie_secure=True,
        dev_auth_bypass=False,
        secret_key="s" * 48,
    ).validate_production_security()


def test_m3_cors_excludes_localhost_in_prod_and_csrf_blocks_untrusted_origin(
    client: TestClient, monkeypatch
):
    prod = Settings(
        _env_file=None,
        cookie_secure=True,
        frontend_url="https://pastime.eleonorvinicius.com",
        app_base_url="https://pastime.eleonorvinicius.com",
        secret_key="s" * 48,
    )
    assert prod.allowed_origins == ["https://pastime.eleonorvinicius.com"]
    assert "http://localhost:5173" not in prod.allowed_origins

    # Log in as admin to acquire session cookie
    login = client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"})
    assert login.status_code == 200

    # Cross-origin mutating request with session cookie -> 403 CSRF block
    evil = client.post(
        "/api/admin/sources/imdb/run",
        headers={"Origin": "https://evil.example"},
    )
    assert evil.status_code == 403
    assert "CSRF" in evil.json()["detail"]

    # Same-origin mutating request -> allowed
    ok = client.post(
        "/api/admin/sources/imdb/run",
        headers={"Origin": "http://localhost:5173"},
    )
    assert ok.status_code == 202

    # In production mode (COOKIE_SECURE=true), missing Origin/Referer without X-Requested-With -> 403
    monkeypatch.setenv("COOKIE_SECURE", "true")
    get_settings.cache_clear()
    try:
        missing_hdrs = client.post("/api/auth/logout")
        assert missing_hdrs.status_code == 403

        with_xhr = client.post(
            "/api/auth/logout",
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        assert with_xhr.status_code == 200
    finally:
        get_settings.cache_clear()


def test_m4_and_m5_security_headers_and_disabled_docs(
    db_session: Session, tmp_path: Path, monkeypatch
):
    (tmp_path / "index.html").write_text("<html><body>pastime</body></html>", encoding="utf-8")
    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("ENABLE_API_DOCS", "false")
    get_settings.cache_clear()
    try:
        app = create_app(run_lifespan=False)

        def _override_db():
            yield db_session

        app.dependency_overrides[get_db] = _override_db
        with TestClient(app) as c:
            res = c.get("/api/health")
            assert res.status_code == 200
            assert res.headers.get("x-content-type-options") == "nosniff"
            assert res.headers.get("x-frame-options") == "DENY"
            assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
            assert "frame-ancestors 'none'" in (res.headers.get("content-security-policy") or "")
            assert "max-age=31536000" in (res.headers.get("strict-transport-security") or "")

            # M5: OpenAPI/Swagger endpoints must return 404 (not 200 or SPA index.html)
            assert c.get("/openapi.json").status_code == 404
            assert c.get("/docs").status_code == 404
            assert c.get("/redoc").status_code == 404
    finally:
        get_settings.cache_clear()


def test_m6_rate_limiting_and_ranking_cooldown(client: TestClient, monkeypatch):
    monkeypatch.setenv("RANKING_RECALC_COOLDOWN_SECONDS", "30")
    monkeypatch.setenv("CRON_RATE_LIMIT_PER_MINUTE", "2")
    monkeypatch.setenv("CRON_SECRET", "valid-secret")
    get_settings.cache_clear()
    rate_limiter.reset()
    try:
        client.post("/api/auth/dev-login", json={"email": "viewer@example.com"})

        first = client.post("/api/ranking/recalculate")
        assert first.status_code == 200

        second = client.post("/api/ranking/recalculate")
        assert second.status_code == 429
        assert "Retry-After" in second.headers

        # Cron endpoint rate limit after 2 requests per minute
        r1 = client.post("/api/internal/cron/tick", headers={"X-Cron-Secret": "wrong"})
        r2 = client.post("/api/internal/cron/tick", headers={"X-Cron-Secret": "wrong"})
        r3 = client.post("/api/internal/cron/tick", headers={"X-Cron-Secret": "wrong"})
        assert r1.status_code == 401
        assert r2.status_code == 401
        assert r3.status_code == 429
    finally:
        rate_limiter.reset()
        get_settings.cache_clear()


def test_m8_external_url_sanitization(db_session: Session):
    assert sanitize_http_url("https://www.imdb.com/title/tt0111161/") == "https://www.imdb.com/title/tt0111161/"
    assert sanitize_http_url("http://example.com/movie") == "http://example.com/movie"
    assert sanitize_http_url("javascript:alert(1)") is None
    assert sanitize_http_url("data:text/html,<script>alert(1)</script>") is None
    assert sanitize_http_url("http:javascript:alert(1)") is None
    assert sanitize_http_url("https://example.com/bad url") is None

    title = Title(
        imdb_id="tt0111161",
        title_type="movie",
        primary_title="The Shawshank Redemption",
        streaming_providers=[],
    )
    db_session.add(title)
    db_session.commit()

    # Malicious URL from MDBList is dropped while score is still saved
    MdbListExtractor().ingest_payload(
        db_session,
        title,
        {"ratings": [{"source": "tomatoes", "value": 91, "url": "javascript:alert(1)"}]},
    )
    # Malicious slug from Trakt is dropped
    TraktExtractor().ingest_payload(
        db_session,
        title,
        [{"type": "movie", "movie": {"rating": 8.8, "votes": 1000, "ids": {"slug": "../evil?x=1"}}}],
    )
    db_session.commit()

    rt = db_session.scalar(
        select(TitleRating).where(TitleRating.title_id == title.id, TitleRating.source_code == "rt_critics")
    )
    trakt = db_session.scalar(
        select(TitleRating).where(TitleRating.title_id == title.id, TitleRating.source_code == "trakt_rating")
    )
    assert rt is not None and rt.source_url is None
    assert trakt is not None and trakt.source_url is None
