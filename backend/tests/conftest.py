from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.database import Base, get_db
from app.main import create_app
from app.security_middleware import rate_limiter
from app.seed import seed_initial_data


@pytest.fixture()
def db_session(monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("JOB_EXECUTION_MODE", "worker")
    monkeypatch.setenv("RANKING_RECALC_COOLDOWN_SECONDS", "0")
    get_settings.cache_clear()
    rate_limiter.reset()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()
    seed_initial_data(db)
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        rate_limiter.reset()
        get_settings.cache_clear()


@pytest.fixture()
def client(db_session: Session) -> TestClient:
    app = create_app(run_lifespan=False)

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
