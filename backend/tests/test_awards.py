from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.jobs.base import upsert_title_rating
from app.jobs.omdb import OmdbExtractor, parse_omdb_awards
from app.models import Title


def test_parse_omdb_awards_formats():
    assert parse_omdb_awards("Won 7 Oscars. 21 wins & 43 nominations total") == (
        21,
        43,
        "Won 7 Oscars. 21 wins & 43 nominations total",
    )
    assert parse_omdb_awards("Won 6 Oscars. Another 50 wins & 28 nominations.") == (
        56,
        28,
        "Won 6 Oscars. Another 50 wins & 28 nominations.",
    )
    assert parse_omdb_awards("Nominated for 1 Oscar. Another 7 wins & 26 nominations.") == (
        7,
        27,
        "Nominated for 1 Oscar. Another 7 wins & 26 nominations.",
    )
    assert parse_omdb_awards("Nominated for 4 Oscars. 36 wins & 52 nominations total") == (
        36,
        52,
        "Nominated for 4 Oscars. 36 wins & 52 nominations total",
    )
    assert parse_omdb_awards("Won 2 Oscars.") == (2, 0, "Won 2 Oscars.")
    assert parse_omdb_awards("Nominated for 3 Primetime Emmys.") == (
        0,
        3,
        "Nominated for 3 Primetime Emmys.",
    )
    assert parse_omdb_awards("1 win & 2 nominations") == (1, 2, "1 win & 2 nominations")
    assert parse_omdb_awards("5 nominations") == (0, 5, "5 nominations")
    assert parse_omdb_awards("N/A") == (0, 0, None)
    assert parse_omdb_awards(None) == (0, 0, None)


def test_omdb_extractor_ingests_awards_and_populates_title(db_session: Session):
    title = Title(
        imdb_id="tt0111161",
        title_type="movie",
        primary_title="The Shawshank Redemption",
        release_year=1994,
        imdb_rating=9.3,
        imdb_votes=2_900_000,
        streaming_providers=[],
    )
    db_session.add(title)
    db_session.commit()

    written = OmdbExtractor().ingest_payload(
        db_session,
        title,
        {
            "Response": "True",
            "Awards": "Nominated for 7 Oscars. 21 wins & 42 nominations total",
            "Metascore": "82",
            "Ratings": [{"Source": "Rotten Tomatoes", "Value": "89%"}],
        },
    )
    db_session.commit()

    assert written >= 3
    assert title.awards_wins == 21
    assert title.awards_nominations == 42
    assert title.awards_summary == "Nominated for 7 Oscars. 21 wins & 42 nominations total"


def test_awards_filter_and_ranking_criterion(client: TestClient, db_session: Session):
    t_won = Title(
        imdb_id="tt0108052",
        title_type="movie",
        primary_title="Schindler's List",
        release_year=1993,
        imdb_rating=8.5,
        imdb_votes=1_400_000,
        awards_wins=91,
        awards_nominations=49,
        awards_summary="Won 7 Oscars. 91 wins & 49 nominations total",
        streaming_providers=[],
    )
    t_nom_only = Title(
        imdb_id="tt0000002",
        title_type="movie",
        primary_title="Nominated Only Movie",
        release_year=2020,
        imdb_rating=8.5,
        imdb_votes=100_000,
        awards_wins=0,
        awards_nominations=5,
        awards_summary="5 nominations",
        streaming_providers=[],
    )
    t_none = Title(
        imdb_id="tt0000003",
        title_type="movie",
        primary_title="No Awards Movie",
        release_year=2021,
        imdb_rating=8.5,
        imdb_votes=100_000,
        awards_wins=0,
        awards_nominations=0,
        awards_summary=None,
        streaming_providers=[],
    )
    db_session.add_all([t_won, t_nom_only, t_none])
    db_session.flush()
    for t in (t_won, t_nom_only, t_none):
        upsert_title_rating(
            db_session,
            title_id=t.id,
            source_code="imdb_rating",
            provider_code="imdb",
            raw_score=8.5,
            raw_scale="10",
            normalized_score=8.5,
            vote_count=t.imdb_votes,
        )
    db_session.commit()

    assert client.post("/api/auth/dev-login", json={"email": "awards@example.com"}).status_code == 200

    # 1. Ranking with awards HIGH (desc: more awards is better)
    base_weights = {
        "imdb_rating": {"level": "low"},
        "rt_critics": {"level": "off"},
        "rt_audience": {"level": "off"},
        "metacritic": {"level": "off"},
        "letterboxd": {"level": "off"},
        "tmdb_rating": {"level": "off"},
        "trakt_rating": {"level": "off"},
        "votes": {"level": "off", "direction": "desc"},
        "awards": {"level": "high", "direction": "desc"},
        "release_year": {"level": "off", "direction": "asc"},
        "runtime_minutes": {"level": "off", "direction": "asc"},
    }
    res_desc = client.put(
        "/api/ranking/config",
        json={"preset_name": "custom", "min_votes_filter": 1000, "weights": base_weights},
    )
    assert res_desc.status_code == 200
    items_desc = client.get("/api/titles").json()["items"]
    assert [i["imdb_id"] for i in items_desc] == ["tt0108052", "tt0000002", "tt0000003"]
    assert "awards" in items_desc[0]["breakdown"]
    assert items_desc[0]["awards_wins"] == 91
    assert items_desc[0]["awards_nominations"] == 49

    # 2. Ranking with awards HIGH (asc: fewer awards is better)
    asc_weights = {**base_weights, "awards": {"level": "high", "direction": "asc"}}
    res_asc = client.put(
        "/api/ranking/config",
        json={"preset_name": "custom", "min_votes_filter": 1000, "weights": asc_weights},
    )
    assert res_asc.status_code == 200
    items_asc = client.get("/api/titles").json()["items"]
    assert [i["imdb_id"] for i in items_asc] == ["tt0000003", "tt0000002", "tt0108052"]

    # 3. Filter awards=won -> only t_won
    r_won = client.get("/api/titles?awards=won")
    assert r_won.status_code == 200
    assert [i["imdb_id"] for i in r_won.json()["items"]] == ["tt0108052"]

    # 4. Filter awards=nominated -> t_won and t_nom_only
    r_nom = client.get("/api/titles?awards=nominated")
    assert r_nom.status_code == 200
    assert {i["imdb_id"] for i in r_nom.json()["items"]} == {"tt0108052", "tt0000002"}

    # 5. Filter awards=won&awards=nominated -> t_won and t_nom_only (excludes t_none)
    r_both = client.get("/api/titles?awards=won&awards=nominated")
    assert r_both.status_code == 200
    assert {i["imdb_id"] for i in r_both.json()["items"]} == {"tt0108052", "tt0000002"}

    # 6. Sort awards_desc -> t_won first, then t_nom_only, then t_none
    r_sort = client.get("/api/titles?sort=awards_desc")
    assert r_sort.status_code == 200
    assert [i["imdb_id"] for i in r_sort.json()["items"]] == ["tt0108052", "tt0000002", "tt0000003"]
