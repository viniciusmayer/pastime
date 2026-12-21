from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.jobs.base import BaseSourceExtractor, ExtractionResult
from app.main import create_app
from app.models import DataSource, JobRun, utcnow


class _FakeExtractor(BaseSourceExtractor):
    code = "imdb"

    def is_api_key_configured(self) -> bool:
        return True

    def run(self, db: Session, config: dict, log):
        log("Fake extractor executado.")
        return ExtractionResult(items_processed=5, items_created=2, items_updated=3)


def test_database_url_normalization_for_neon():
    s1 = Settings(database_url="postgres://u:p@ep-test.neon.tech/neondb?sslmode=require")
    assert s1.normalized_database_url == "postgresql+psycopg://u:p@ep-test.neon.tech/neondb?sslmode=require"

    s2 = Settings(database_url="postgresql://u:p@ep-test.neon.tech/neondb?sslmode=require")
    assert s2.normalized_database_url == "postgresql+psycopg://u:p@ep-test.neon.tech/neondb?sslmode=require"

    s3 = Settings(database_url="postgresql+psycopg://u:p@localhost:5432/pastime")
    assert s3.normalized_database_url == "postgresql+psycopg://u:p@localhost:5432/pastime"


def test_cron_endpoints_require_valid_secret(client: TestClient, monkeypatch):
    # Without CRON_SECRET configured -> 503
    monkeypatch.setenv("CRON_SECRET", "")
    get_settings.cache_clear()
    try:
        assert client.post("/api/internal/cron/tick").status_code == 503
        assert client.post("/api/internal/cron/run/imdb").status_code == 503

        # With CRON_SECRET configured -> 401 on missing/invalid secret
        monkeypatch.setenv("CRON_SECRET", "super-secret-cron-token")
        get_settings.cache_clear()
        assert client.post("/api/internal/cron/tick").status_code == 401
        assert client.post("/api/internal/cron/tick", headers={"X-Cron-Secret": "wrong"}).status_code == 401
    finally:
        get_settings.cache_clear()


def test_cron_tick_executes_due_sources_and_skips_future_ones(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setenv("CRON_SECRET", "super-secret-cron-token")
    get_settings.cache_clear()

    # Mark imdb as due, and all other sources as future or disabled
    now = utcnow()
    for src in db_session.scalars(select(DataSource)).all():
        if src.code == "imdb":
            src.enabled = True
            src.next_run_at = now - timedelta(minutes=5)
        else:
            src.enabled = True
            src.next_run_at = now + timedelta(hours=12)
    db_session.commit()

    monkeypatch.setattr("app.jobs.router.get_extractor", lambda _code: _FakeExtractor())
    monkeypatch.setattr("app.jobs.runner.get_extractor", lambda _code: _FakeExtractor())

    try:
        resp = client.post(
            "/api/internal/cron/tick",
            headers={"Authorization": "Bearer super-secret-cron-token"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["executed"]) == 1
        assert data["executed"][0]["code"] == "imdb"
        assert data["executed"][0]["status"] == "success"
        assert data["executed"][0]["items_processed"] == 5

        skipped_codes = {s["code"] for s in data["skipped"]}
        assert "tmdb" in skipped_codes
    finally:
        get_settings.cache_clear()


def test_inline_job_execution_mode_runs_synchronously(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setenv("JOB_EXECUTION_MODE", "inline")
    get_settings.cache_clear()
    monkeypatch.setattr("app.jobs.runner.get_extractor", lambda _code: _FakeExtractor())

    try:
        login = client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"})
        assert login.status_code == 200

        resp = client.post("/api/admin/sources/imdb/run")
        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == "success"
        assert body["items_processed"] == 5
        assert body["items_created"] == 2

        persisted = db_session.scalar(select(JobRun).where(JobRun.id == body["id"]))
        assert persisted is not None
        assert persisted.status == "success"
    finally:
        get_settings.cache_clear()


def test_static_spa_serving_does_not_shadow_api(db_session: Session, tmp_path: Path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('pastime');", encoding="utf-8")
    (tmp_path / "index.html").write_text("<html><title>pastime</title></html>", encoding="utf-8")

    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        app = create_app(run_lifespan=False)

        def _override_db():
            yield db_session

        app.dependency_overrides[get_db] = _override_db
        with TestClient(app) as c:
            root = c.get("/")
            assert root.status_code == 200
            assert "<title>pastime</title>" in root.text

            spa_route = c.get("/ranking")
            assert spa_route.status_code == 200
            assert "<title>pastime</title>" in spa_route.text

            asset = c.get("/assets/app.js")
            assert asset.status_code == 200
            assert "pastime" in asset.text

            health = c.get("/api/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"

            missing_api = c.get("/api/does-not-exist")
            assert missing_api.status_code == 404
    finally:
        get_settings.cache_clear()
