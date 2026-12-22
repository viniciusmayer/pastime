from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.jobs.base import upsert_title_rating
from app.models import Genre, Title, TitleGenre


def _seed_catalog_for_filters(db: Session) -> None:
    g_action = Genre(name="Action")
    g_drama = Genre(name="Drama")
    g_scifi = Genre(name="Sci-Fi")
    db.add_all([g_action, g_drama, g_scifi])
    db.flush()

    t1 = Title(
        imdb_id="tt0133093",
        title_type="movie",
        primary_title="The Matrix",
        release_year=1999,
        runtime_minutes=136,
        imdb_rating=8.7,
        imdb_votes=2_000_000,
        streaming_providers=[
            {"name": "Max", "logo_url": "https://img/max.png", "type": "flatrate"},
            {"name": "Amazon Prime Video", "logo_url": "https://img/prime.png", "type": "flatrate"},
        ],
    )
    t2 = Title(
        imdb_id="tt0903747",
        title_type="tvSeries",
        primary_title="Breaking Bad",
        release_year=2008,
        runtime_minutes=45,
        imdb_rating=9.5,
        imdb_votes=2_200_000,
        streaming_providers=[
            {"name": "Netflix", "logo_url": "https://img/netflix.png", "type": "flatrate"},
        ],
    )
    t3 = Title(
        imdb_id="tt7366338",
        title_type="tvMiniSeries",
        primary_title="Chernobyl",
        release_year=2019,
        runtime_minutes=60,
        imdb_rating=9.3,
        imdb_votes=850_000,
        streaming_providers=[
            {"name": "Max", "logo_url": "https://img/max.png", "type": "flatrate"},
        ],
    )
    t4 = Title(
        imdb_id="tt1234567",
        title_type="movie",
        primary_title="Mid Score Sci-Fi",
        release_year=2021,
        runtime_minutes=110,
        imdb_rating=7.4,
        imdb_votes=50_000,
        streaming_providers=[
            {"name": "Disney Plus", "logo_url": "https://img/disney.png", "type": "flatrate"},
        ],
    )
    db.add_all([t1, t2, t3, t4])
    db.flush()

    # Genres: t1 = Action+Sci-Fi, t2 = Drama, t3 = Drama, t4 = Sci-Fi
    db.add_all(
        [
            TitleGenre(title_id=t1.id, genre_id=g_action.id),
            TitleGenre(title_id=t1.id, genre_id=g_scifi.id),
            TitleGenre(title_id=t2.id, genre_id=g_drama.id),
            TitleGenre(title_id=t3.id, genre_id=g_drama.id),
            TitleGenre(title_id=t4.id, genre_id=g_scifi.id),
        ]
    )

    for title in (t1, t2, t3, t4):
        upsert_title_rating(
            db,
            title_id=title.id,
            source_code="imdb_rating",
            provider_code="imdb",
            raw_score=float(title.imdb_rating or 0),
            raw_scale="10",
            normalized_score=float(title.imdb_rating or 0),
            vote_count=title.imdb_votes,
        )

    db.commit()


def test_multi_type_genre_and_score_range_filters(client: TestClient, db_session: Session):
    _seed_catalog_for_filters(db_session)
    login = client.post("/api/auth/dev-login", json={"email": "viewer@example.com"})
    assert login.status_code == 200

    # Set weights to IMDb-only so scores match imdb_rating predictably
    cfg_resp = client.put(
        "/api/ranking/config",
        json={
            "preset_name": "custom",
            "min_votes_filter": 1000,
            "weights": {
                "imdb_rating": {"level": "high"},
                "rt_critics": {"level": "off"},
                "rt_audience": {"level": "off"},
                "metacritic": {"level": "off"},
                "letterboxd": {"level": "off"},
                "tmdb_rating": {"level": "off"},
                "trakt_rating": {"level": "off"},
                "votes": {"level": "off", "direction": "desc"},
                "release_year": {"level": "off", "direction": "asc"},
                "runtime_minutes": {"level": "off", "direction": "asc"},
            },
        },
    )
    assert cfg_resp.status_code == 200

    # 1. Multi-select title_type: movie + tvSeries (excludes tvMiniSeries)
    r_types = client.get("/api/titles?title_type=movie&title_type=tvSeries")
    assert r_types.status_code == 200
    ids_types = {item["imdb_id"] for item in r_types.json()["items"]}
    assert ids_types == {"tt0133093", "tt0903747", "tt1234567"}

    # 2. Multi-select genre OR: Action OR Sci-Fi -> t1 and t4 (no duplicates!)
    r_genre_or = client.get("/api/titles?genre=Action&genre=Sci-Fi&genre_mode=or")
    assert r_genre_or.status_code == 200
    assert r_genre_or.json()["total"] == 2
    assert {item["imdb_id"] for item in r_genre_or.json()["items"]} == {"tt0133093", "tt1234567"}

    # 3. Multi-select genre AND: Action AND Sci-Fi -> only t1
    r_genre_and = client.get("/api/titles?genre=Action&genre=Sci-Fi&genre_mode=and")
    assert r_genre_and.status_code == 200
    assert r_genre_and.json()["total"] == 1
    assert r_genre_and.json()["items"][0]["imdb_id"] == "tt0133093"

    # 4. Score range filter: between 7.0 and 8.8 -> t1 (8.7) and t4 (7.4)
    r_score = client.get("/api/titles?min_score=7.0&max_score=8.8")
    assert r_score.status_code == 200
    assert {item["imdb_id"] for item in r_score.json()["items"]} == {"tt0133093", "tt1234567"}

    # Score range narrow: 7.0 to 8.0 -> only t4 (7.4)
    r_score_narrow = client.get("/api/titles?min_score=7.0&max_score=8.0")
    assert r_score_narrow.status_code == 200
    assert [item["imdb_id"] for item in r_score_narrow.json()["items"]] == ["tt1234567"]


def test_streaming_provider_filters_and_user_platforms(client: TestClient, db_session: Session):
    _seed_catalog_for_filters(db_session)
    login = client.post("/api/auth/dev-login", json={"email": "streamer@example.com"})
    assert login.status_code == 200

    # Stats returns available streaming providers sorted by title count
    stats_before = client.get("/api/catalog/stats").json()
    provider_names = [p["name"] for p in stats_before["streaming_providers"]]
    assert provider_names[0] == "Max"  # 2 titles
    assert set(provider_names) == {"Max", "Amazon Prime Video", "Netflix", "Disney Plus"}
    assert stats_before["user_streaming_providers"] == []

    # my_streamings=true before configuring any platform -> returns 0 cleanly
    r_empty = client.get("/api/titles?my_streamings=true")
    assert r_empty.status_code == 200
    assert r_empty.json()["total"] == 0

    # Save user's subscribed platforms quickly via dedicated endpoint
    save_resp = client.put(
        "/api/ranking/streaming-providers",
        json={"streaming_providers": ["Netflix", "Disney Plus"]},
    )
    assert save_resp.status_code == 200
    assert save_resp.json()["streaming_providers"] == ["Netflix", "Disney Plus"]

    # Stats now reflects user's platforms
    stats_after = client.get("/api/catalog/stats").json()
    assert stats_after["user_streaming_providers"] == ["Netflix", "Disney Plus"]

    # my_streamings=true returns Breaking Bad (Netflix) + Mid Score Sci-Fi (Disney Plus)
    r_mine = client.get("/api/titles?my_streamings=true")
    assert r_mine.status_code == 200
    assert {item["imdb_id"] for item in r_mine.json()["items"]} == {"tt0903747", "tt1234567"}

    # Specific platform filter: Max -> Matrix + Chernobyl
    r_max = client.get("/api/titles?streaming_provider=Max")
    assert r_max.status_code == 200
    assert {item["imdb_id"] for item in r_max.json()["items"]} == {"tt0133093", "tt7366338"}

    # Combined: my_streamings=true + extra specific provider (Max) -> all 4 titles
    r_combined = client.get("/api/titles?my_streamings=true&streaming_provider=Max")
    assert r_combined.status_code == 200
    assert r_combined.json()["total"] == 4
