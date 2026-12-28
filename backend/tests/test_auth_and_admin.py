from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User


def test_vinicius_is_seeded_as_admin(db_session: Session):
    admin = db_session.scalar(select(User).where(User.email == "viniciusmayer@gmail.com"))
    assert admin is not None
    assert admin.role == "admin"


def test_admin_endpoints_restricted_to_admin(client: TestClient):
    # Unauthenticated -> 401
    assert client.get("/api/admin/sources").status_code == 401

    # Normal user -> 403
    login_user = client.post("/api/auth/dev-login", json={"email": "normal@example.com"})
    assert login_user.status_code == 200
    assert login_user.json()["role"] == "user"
    assert client.get("/api/admin/sources").status_code == 403
    assert client.post("/api/admin/sources/imdb/run").status_code == 403

    # Admin user (viniciusmayer@gmail.com) -> 200
    login_admin = client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"})
    assert login_admin.status_code == 200
    assert login_admin.json()["role"] == "admin"

    sources_resp = client.get("/api/admin/sources")
    assert sources_resp.status_code == 200
    codes = {s["code"] for s in sources_resp.json()}
    assert {"imdb", "tmdb", "mdblist", "omdb", "trakt"}.issubset(codes)


def test_admin_cron_validation_and_manual_trigger(client: TestClient):
    client.post("/api/auth/dev-login", json={"email": "viniciusmayer@gmail.com"})

    # Invalid cron expression -> 422
    bad_cron = client.patch("/api/admin/sources/imdb", json={"cron_expression": "not-a-cron"})
    assert bad_cron.status_code == 422

    # Valid daily_sync cadence preset -> 200 & next_run_at populated
    ok_cron = client.patch(
        "/api/admin/sources/imdb",
        json={"enabled": True, "cron_expression": "0 0 * * 0", "config_json": {"min_votes": 2500}},
    )
    assert ok_cron.status_code == 200
    body = ok_cron.json()
    assert body["cron_expression"] == "0 0 * * 0"
    assert body["config_json"]["min_votes"] == 2500
    assert body["next_run_at"] is not None

    # Valid custom UTC cron expression on dedicated source (omdb) -> 200
    ok_dedicated = client.patch(
        "/api/admin/sources/omdb",
        json={"enabled": True, "cron_expression": "15 4 * * *"},
    )
    assert ok_dedicated.status_code == 200
    assert ok_dedicated.json()["cron_expression"] == "15 4 * * *"

    # Enqueue manual job run -> 202
    run_resp = client.post("/api/admin/sources/imdb/run")
    assert run_resp.status_code == 202
    assert run_resp.json()["status"] == "queued"

    # Duplicate manual run while queued -> 409
    dup_resp = client.post("/api/admin/sources/imdb/run")
    assert dup_resp.status_code == 409
