from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.jobs.base import upsert_title_rating
from app.models import Title, User
from app.ranking.engine import recalculate_user_ranking
from app.schemas import AttributeWeightConfig, RankingWeights


def _seed_sample_titles(db: Session) -> tuple[Title, Title]:
    classic = Title(
        imdb_id="tt0050083",
        title_type="movie",
        primary_title="12 Angry Men",
        release_year=1957,
        runtime_minutes=96,
        imdb_rating=9.0,
        imdb_votes=900_000,
        streaming_providers=[],
    )
    modern = Title(
        imdb_id="tt15398776",
        title_type="movie",
        primary_title="Oppenheimer",
        release_year=2023,
        runtime_minutes=180,
        imdb_rating=8.4,
        imdb_votes=800_000,
        streaming_providers=[],
    )
    db.add_all([classic, modern])
    db.flush()

    upsert_title_rating(
        db,
        title_id=classic.id,
        source_code="imdb_rating",
        provider_code="imdb",
        raw_score=9.0,
        raw_scale="10",
        normalized_score=9.0,
        vote_count=900_000,
    )
    upsert_title_rating(
        db,
        title_id=classic.id,
        source_code="rt_critics",
        provider_code="mdblist",
        raw_score=100,
        raw_scale="100",
        normalized_score=10.0,
    )

    # Modern has IMDb + Metacritic + RT Critics + Letterboxd
    upsert_title_rating(
        db,
        title_id=modern.id,
        source_code="imdb_rating",
        provider_code="imdb",
        raw_score=8.4,
        raw_scale="10",
        normalized_score=8.4,
        vote_count=800_000,
    )
    upsert_title_rating(
        db,
        title_id=modern.id,
        source_code="rt_critics",
        provider_code="mdblist",
        raw_score=93,
        raw_scale="100",
        normalized_score=9.3,
    )
    upsert_title_rating(
        db,
        title_id=modern.id,
        source_code="metacritic",
        provider_code="mdblist",
        raw_score=90,
        raw_scale="100",
        normalized_score=9.0,
    )
    db.commit()
    return classic, modern


def test_missing_source_does_not_penalize_title(db_session: Session):
    classic, modern = _seed_sample_titles(db_session)
    user = User(email="alice@example.com", name="Alice", role="user")
    db_session.add(user)
    db_session.commit()

    from app.seed import ensure_default_ranking_config

    cfg = ensure_default_ranking_config(db_session, user)
    cfg.weights_json = RankingWeights(
        imdb_rating=AttributeWeightConfig(level="high"),
        rt_critics=AttributeWeightConfig(level="high"),
        rt_audience=AttributeWeightConfig(level="off"),
        metacritic=AttributeWeightConfig(level="high"),
        letterboxd=AttributeWeightConfig(level="off"),
        tmdb_rating=AttributeWeightConfig(level="off"),
        trakt_rating=AttributeWeightConfig(level="off"),
        votes=AttributeWeightConfig(level="off", direction="desc"),
        release_year=AttributeWeightConfig(level="off", direction="asc"),
        runtime_minutes=AttributeWeightConfig(level="off", direction="asc"),
    ).model_dump()
    db_session.commit()

    count, _ = recalculate_user_ranking(db_session, user)
    assert count == 2

    from sqlalchemy import select
    from app.models import UserTitleRanking

    rankings = {
        r.title_id: r.score
        for r in db_session.scalars(select(UserTitleRanking).where(UserTitleRanking.user_id == user.id)).all()
    }
    # Classic has IMDb 9.0 + RT 10.0 (no Metacritic) => average 9.50, NOT penalized!
    assert rankings[classic.id] == 9.5
    # Modern has IMDb 8.4 + RT 9.3 + Metacritic 9.0 => average 8.90
    assert rankings[modern.id] == 8.9
    assert rankings[classic.id] > rankings[modern.id]


def test_direction_changes_ranking_and_per_user_isolation(client: TestClient, db_session: Session):
    classic, modern = _seed_sample_titles(db_session)

    # User 1 logs in and prefers OLDER movies strongly
    r1 = client.post("/api/auth/dev-login", json={"email": "user1@example.com"})
    assert r1.status_code == 200

    weights_older = RankingWeights(
        imdb_rating=AttributeWeightConfig(level="low"),
        rt_critics=AttributeWeightConfig(level="off"),
        rt_audience=AttributeWeightConfig(level="off"),
        metacritic=AttributeWeightConfig(level="off"),
        letterboxd=AttributeWeightConfig(level="off"),
        tmdb_rating=AttributeWeightConfig(level="off"),
        trakt_rating=AttributeWeightConfig(level="off"),
        votes=AttributeWeightConfig(level="off", direction="desc"),
        release_year=AttributeWeightConfig(level="high", direction="asc"),
        runtime_minutes=AttributeWeightConfig(level="off", direction="asc"),
    ).model_dump()

    res_cfg1 = client.put(
        "/api/ranking/config",
        json={"preset_name": "custom", "weights": weights_older, "min_votes_filter": 1000},
    )
    assert res_cfg1.status_code == 200
    assert res_cfg1.json()["titles_ranked"] == 2

    list_u1 = client.get("/api/titles").json()["items"]
    assert list_u1[0]["imdb_id"] == classic.imdb_id

    # User 1 marks classic as watched -> disappears from unwatched list
    state_res = client.put(f"/api/titles/{classic.id}/state", json={"watched": True})
    assert state_res.status_code == 200
    assert state_res.json()["watched"] is True

    unwatched_u1 = client.get("/api/titles?status=unwatched").json()["items"]
    assert len(unwatched_u1) == 1
    assert unwatched_u1[0]["imdb_id"] == modern.imdb_id

    # User 2 logs in and prefers NEWER movies strongly
    r2 = client.post("/api/auth/dev-login", json={"email": "user2@example.com"})
    assert r2.status_code == 200

    weights_newer = RankingWeights(
        imdb_rating=AttributeWeightConfig(level="low"),
        rt_critics=AttributeWeightConfig(level="off"),
        rt_audience=AttributeWeightConfig(level="off"),
        metacritic=AttributeWeightConfig(level="off"),
        letterboxd=AttributeWeightConfig(level="off"),
        tmdb_rating=AttributeWeightConfig(level="off"),
        trakt_rating=AttributeWeightConfig(level="off"),
        votes=AttributeWeightConfig(level="off", direction="desc"),
        release_year=AttributeWeightConfig(level="high", direction="desc"),
        runtime_minutes=AttributeWeightConfig(level="off", direction="asc"),
    ).model_dump()

    res_cfg2 = client.put(
        "/api/ranking/config",
        json={"preset_name": "custom", "weights": weights_newer, "min_votes_filter": 1000},
    )
    assert res_cfg2.status_code == 200

    # User 2 still sees BOTH titles unwatched, and modern ranks #1!
    list_u2 = client.get("/api/titles?status=unwatched").json()["items"]
    assert len(list_u2) == 2
    assert list_u2[0]["imdb_id"] == modern.imdb_id
    assert "release_year" in list_u2[0]["breakdown"]

    # Recalculating again with different weights populates score_delta
    res_cfg2_again = client.put(
        "/api/ranking/config",
        json={"preset_name": "custom", "weights": weights_older, "min_votes_filter": 1000},
    )
    assert res_cfg2_again.status_code == 200
    list_u2_after = client.get("/api/titles?status=unwatched").json()["items"]
    assert list_u2_after[0]["imdb_id"] == classic.imdb_id
    assert list_u2_after[0]["score_delta"] is not None
    assert list_u2_after[0]["score_delta"] > 0


def test_new_user_receives_expected_default_ranking_criteria(client: TestClient):
    res = client.post("/api/auth/dev-login", json={"email": "newbie@example.com"})
    assert res.status_code == 200

    cfg = client.get("/api/ranking/config").json()
    assert cfg["min_votes_filter"] == 1000
    w = cfg["weights"]
    assert w["imdb_rating"]["level"] == "high"
    assert w["rt_critics"]["level"] == "medium"
    assert w["rt_audience"]["level"] == "medium"
    assert w["metacritic"]["level"] == "medium"
    assert w["letterboxd"]["level"] == "medium"
    assert w["tmdb_rating"]["level"] == "low"
    assert w["trakt_rating"]["level"] == "low"
    assert w["release_year"] == {"level": "low", "direction": "asc"}
    assert w["votes"] == {"level": "medium", "direction": "desc"}
    assert w["awards"] == {"level": "medium", "direction": "desc"}
    assert w["runtime_minutes"] == {"level": "low", "direction": "asc"}
