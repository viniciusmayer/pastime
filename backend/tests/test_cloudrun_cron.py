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


def test_stale_running_job_is_auto_reaped_and_source_unlocked(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setenv("JOB_EXECUTION_MODE", "inline")
    monkeypatch.setenv("STALE_JOB_TIMEOUT_MINUTES", "20")
    get_settings.cache_clear()
    monkeypatch.setattr("app.jobs.runner.get_extractor", lambda _code: _FakeExtractor())

    imdb = db_session.scalar(select(DataSource).where(DataSource.code == "imdb"))
    assert imdb is not None

    # Simulate a zombie run left in `running` from 2 hours ago with past next_run_at
    old_time = utcnow() - timedelta(hours=2)
    zombie = JobRun(
        source_id=imdb.id,
        trigger_type="manual",
        status="running",
        started_at=old_time,
        created_at=old_time,
        log_output="[14:50:29] Iniciando extração...",
    )
    imdb.last_status = "running"
    imdb.last_run_at = None
    imdb.next_run_at = old_time
    db_session.add(zombie)
    db_session.commit()
    zombie_id = zombie.id

    try:
        login = client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"})
        assert login.status_code == 200

        # Listing sources automatically reaps the stale job and recalculates next_run_at
        sources_resp = client.get("/api/admin/sources")
        assert sources_resp.status_code == 200
        imdb_out = next(s for s in sources_resp.json() if s["code"] == "imdb")
        assert imdb_out["last_status"] == "failed"
        assert imdb_out["last_run_at"] is not None

        db_session.expire_all()
        reaped_run = db_session.scalar(select(JobRun).where(JobRun.id == zombie_id))
        assert reaped_run is not None
        assert reaped_run.status == "failed"
        assert reaped_run.finished_at is not None
        assert "Iniciando extração" in (reaped_run.log_output or "")
        assert "interrompida abruptamente" in (reaped_run.error_message or "")

        # Now triggering IMDb again succeeds instead of returning 409 Conflict
        run_resp = client.post("/api/admin/sources/imdb/run")
        assert run_resp.status_code == 202
        assert run_resp.json()["status"] == "success"
    finally:
        get_settings.cache_clear()


def test_admin_can_manually_cancel_running_job(client: TestClient, db_session: Session):
    imdb = db_session.scalar(select(DataSource).where(DataSource.code == "imdb"))
    assert imdb is not None

    active = JobRun(
        source_id=imdb.id,
        trigger_type="manual",
        status="running",
        started_at=utcnow(),
    )
    imdb.last_status = "running"
    db_session.add(active)
    db_session.commit()

    client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"})
    cancel_resp = client.post(f"/api/admin/jobs/runs/{active.id}/cancel")
    assert cancel_resp.status_code == 200
    body = cancel_resp.json()
    assert body["status"] == "failed"
    assert body["finished_at"] is not None
    assert "cancelada manualmente" in (body["error_message"] or "")

    # Canceling an already-finished run returns 409
    again = client.post(f"/api/admin/jobs/runs/{active.id}/cancel")
    assert again.status_code == 409


def test_scheduler_mode_skips_dedicated_in_tick_and_syncs_cloud_scheduler(
    client: TestClient, db_session: Session, monkeypatch
):
    from app.jobs.cloud_scheduler import CloudSchedulerJobInfo, cloud_scheduler, parse_scheduler_job

    # 1. Verify Cloud Scheduler response parser
    parsed_ok = parse_scheduler_job(
        {
            "name": "projects/p/locations/us-east1/jobs/pastime-daily-sync",
            "schedule": "0 6 * * *",
            "timeZone": "UTC",
            "state": "ENABLED",
            "httpTarget": {"uri": "https://example.run.app/api/internal/cron/tick"},
            "lastAttemptTime": "2026-12-28T06:00:00Z",
            "scheduleTime": "2026-12-29T06:00:00Z",
            "status": {},
        }
    )
    assert parsed_ok.job_id == "pastime-daily-sync"
    assert parsed_ok.last_status_ok is True
    assert parsed_ok.last_status_message == "OK"

    parsed_err = parse_scheduler_job(
        {
            "name": "projects/p/locations/us-east1/jobs/pastime-omdb",
            "schedule": "30 6 * * *",
            "state": "ENABLED",
            "lastAttemptTime": "2026-12-28T06:30:00Z",
            "status": {"code": 4, "message": "DEADLINE_EXCEEDED"},
        }
    )
    assert parsed_err.last_status_ok is False
    assert parsed_err.last_status_code == 4

    # 2. Verify /tick skips dedicated sources (like omdb)
    monkeypatch.setenv("CRON_SECRET", "super-secret-cron-token")
    monkeypatch.setenv("GCP_PROJECT_ID", "pastime-518414")
    monkeypatch.setenv("GCP_REGION", "us-east1")
    get_settings.cache_clear()

    now = utcnow()
    for src in db_session.scalars(select(DataSource)).all():
        src.enabled = True
        src.next_run_at = now - timedelta(minutes=5)
        src.scheduler_mode = "dedicated" if src.code == "omdb" else "daily_sync"
    db_session.commit()

    monkeypatch.setattr("app.jobs.router.get_extractor", lambda _code: _FakeExtractor())
    monkeypatch.setattr("app.jobs.runner.get_extractor", lambda _code: _FakeExtractor())

    calls: list[tuple[str, str]] = []

    def fake_list_jobs():
        return [
            CloudSchedulerJobInfo(
                job_id="pastime-daily-sync",
                full_name="projects/pastime-518414/locations/us-east1/jobs/pastime-daily-sync",
                schedule="0 6 * * *",
                time_zone="UTC",
                state="ENABLED",
                uri="https://pastime.run.app/api/internal/cron/tick",
                last_attempt_time="2026-12-28T06:00:00Z",
                schedule_time="2026-12-29T06:00:00Z",
                last_status_code=0,
                last_status_ok=True,
                last_status_message="OK",
            ),
            CloudSchedulerJobInfo(
                job_id="pastime-omdb",
                full_name="projects/pastime-518414/locations/us-east1/jobs/pastime-omdb",
                schedule="30 6 * * *",
                time_zone="UTC",
                state="ENABLED",
                uri="https://pastime.run.app/api/internal/cron/run/omdb",
                schedule_time="2026-12-29T06:30:00Z",
                last_status_ok=None,
                last_status_message="Ainda não executado",
            ),
        ]

    def fake_upsert(job_id, **kwargs):
        calls.append(("upsert", job_id))
        return CloudSchedulerJobInfo(
            job_id=job_id,
            full_name=f"projects/pastime-518414/locations/us-east1/jobs/{job_id}",
            schedule=kwargs["schedule"],
            time_zone=kwargs.get("time_zone", "UTC"),
            state="ENABLED" if kwargs.get("enabled", True) else "PAUSED",
            uri=kwargs["uri"],
        )

    def fake_delete(job_id):
        calls.append(("delete", job_id))
        return True

    monkeypatch.setattr(cloud_scheduler, "list_jobs", fake_list_jobs)
    monkeypatch.setattr(cloud_scheduler, "upsert_job", fake_upsert)
    monkeypatch.setattr(cloud_scheduler, "delete_job", fake_delete)

    try:
        tick_resp = client.post(
            "/api/internal/cron/tick",
            headers={"X-Cron-Secret": "super-secret-cron-token"},
        )
        assert tick_resp.status_code == 200
        tick_data = tick_resp.json()
        skipped_map = {s["code"]: s["reason"] for s in tick_data["skipped"]}
        assert skipped_map.get("omdb") == "dedicated_scheduler"

        # 3. Admin overview endpoint returns daily_sync_job and dedicated_jobs["omdb"]
        assert client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"}).status_code == 200
        ov = client.get("/api/admin/scheduler")
        assert ov.status_code == 200
        ov_body = ov.json()
        assert ov_body["configured"] is True
        assert ov_body["total_jobs"] == 2
        assert ov_body["daily_sync_job"]["job_id"] == "pastime-daily-sync"
        assert "omdb" in ov_body["dedicated_jobs"]

        # 4. Update daily sync cron
        upd = client.patch(
            "/api/admin/scheduler/daily-sync",
            json={"schedule": "15 6 * * *", "time_zone": "UTC", "enabled": True},
        )
        assert upd.status_code == 200
        assert upd.json()["schedule"] == "15 6 * * *"
        assert ("upsert", "pastime-daily-sync") in calls

        # 5. Switch tmdb to dedicated -> upserts pastime-tmdb; switch back -> deletes pastime-tmdb
        to_ded = client.patch(
            "/api/admin/sources/tmdb",
            json={"scheduler_mode": "dedicated", "cron_expression": "45 6 * * *", "enabled": True},
        )
        assert to_ded.status_code == 200
        assert to_ded.json()["scheduler_mode"] == "dedicated"
        assert ("upsert", "pastime-tmdb") in calls

        to_gen = client.patch(
            "/api/admin/sources/tmdb",
            json={"scheduler_mode": "daily_sync"},
        )
        assert to_gen.status_code == 200
        assert to_gen.json()["scheduler_mode"] == "daily_sync"
        assert to_gen.json()["cron_expression"] == "0 0 * * *"
        assert ("delete", "pastime-tmdb") in calls

        # 6. daily_sync rejects non-preset cron expressions, accepts the 4 canonical presets
        bad_cron = client.patch(
            "/api/admin/sources/tmdb",
            json={"scheduler_mode": "daily_sync", "cron_expression": "15 4 * * *"},
        )
        assert bad_cron.status_code == 422

        biweekly = client.patch(
            "/api/admin/sources/tmdb",
            json={"scheduler_mode": "daily_sync", "cron_expression": "0 0 1,15 * *"},
        )
        assert biweekly.status_code == 200
        assert biweekly.json()["cron_expression"] == "0 0 1,15 * *"
    finally:
        get_settings.cache_clear()


def test_user_timezone_profile_and_local_daily_sync_chaining(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setenv("GCP_PROJECT_ID", "")
    monkeypatch.setenv("JOB_EXECUTION_MODE", "inline")
    get_settings.cache_clear()
    monkeypatch.setattr("app.jobs.router.get_extractor", lambda _code: _FakeExtractor())
    monkeypatch.setattr("app.jobs.runner.get_extractor", lambda _code: _FakeExtractor())

    try:
        login = client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"})
        assert login.status_code == 200
        assert login.json()["timezone"] == "America/Sao_Paulo"

        # Update user timezone to Europe/Lisbon
        upd = client.put("/api/auth/profile", json={"timezone": "Europe/Lisbon"})
        assert upd.status_code == 200
        assert upd.json()["timezone"] == "Europe/Lisbon"

        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["timezone"] == "Europe/Lisbon"

        # Invalid timezone is rejected
        bad = client.put("/api/auth/profile", json={"timezone": "not a timezone!!!"})
        assert bad.status_code == 422

        # Local mode trigger of generic daily sync runs enabled daily_sync sources in order,
        # skipping disabled sources and dedicated sources (omdb)
        for src in db_session.scalars(select(DataSource)).all():
            if src.code in ("imdb", "tmdb"):
                src.enabled = True
                src.scheduler_mode = "daily_sync"
            elif src.code == "omdb":
                src.enabled = True
                src.scheduler_mode = "dedicated"
            else:
                src.enabled = False
                src.scheduler_mode = "daily_sync"
        db_session.commit()

        trigger = client.post("/api/admin/scheduler/daily-sync/run")
        assert trigger.status_code == 200
        body = trigger.json()
        assert body["mode"] == "local"
        assert [item["code"] for item in body["executed"]] == ["imdb", "tmdb"]
        skipped_map = {item["code"]: item["reason"] for item in body["skipped"]}
        assert skipped_map.get("omdb") == "dedicated_scheduler"
    finally:
        get_settings.cache_clear()


def test_cron_tick_recalculates_rankings_once_for_entire_chain(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setenv("CRON_SECRET", "super-secret-cron-token")
    get_settings.cache_clear()

    now = utcnow()
    for src in db_session.scalars(select(DataSource)).all():
        if src.code in ("imdb", "tmdb"):
            src.enabled = True
            src.scheduler_mode = "daily_sync"
            src.next_run_at = now - timedelta(minutes=5)
        else:
            src.enabled = False
    db_session.commit()

    monkeypatch.setattr("app.jobs.router.get_extractor", lambda _code: _FakeExtractor())
    monkeypatch.setattr("app.jobs.runner.get_extractor", lambda _code: _FakeExtractor())

    recalc_calls = 0

    def fake_recalc(_db):
        nonlocal recalc_calls
        recalc_calls += 1
        return 1

    monkeypatch.setattr("app.ranking.engine.recalculate_all_users_rankings", fake_recalc)

    try:
        resp = client.post(
            "/api/internal/cron/tick",
            headers={"X-Cron-Secret": "super-secret-cron-token"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert [item["code"] for item in data["executed"]] == ["imdb", "tmdb"]
        assert recalc_calls == 1
    finally:
        get_settings.cache_clear()


def test_cron_tick_respects_time_budget_and_skips_remaining_sources(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setenv("CRON_SECRET", "super-secret-cron-token")
    monkeypatch.setenv("CRON_TICK_TIME_BUDGET_SECONDS", "10")
    get_settings.cache_clear()

    now = utcnow()
    for src in db_session.scalars(select(DataSource)).all():
        if src.code in ("imdb", "tmdb"):
            src.enabled = True
            src.scheduler_mode = "daily_sync"
            src.next_run_at = now - timedelta(minutes=5)
        else:
            src.enabled = False
    db_session.commit()

    monkeypatch.setattr("app.jobs.router.get_extractor", lambda _code: _FakeExtractor())
    monkeypatch.setattr("app.jobs.runner.get_extractor", lambda _code: _FakeExtractor())

    # 1st call = chain_start (0.0), 2nd call = before imdb (1.0 -> OK), 3rd call = before tmdb (15.0 -> over budget)
    clock_values = iter([0.0, 1.0, 15.0])
    monkeypatch.setattr("app.jobs.router._monotonic", lambda: next(clock_values, 15.0))

    try:
        resp = client.post(
            "/api/internal/cron/tick",
            headers={"X-Cron-Secret": "super-secret-cron-token"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert [item["code"] for item in data["executed"]] == ["imdb"]
        skipped_map = {item["code"]: item["reason"] for item in data["skipped"]}
        assert skipped_map.get("tmdb") == "time_budget_exceeded"
    finally:
        get_settings.cache_clear()
