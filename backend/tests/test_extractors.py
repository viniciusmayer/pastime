from __future__ import annotations

import io

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobs.imdb import ImdbDatasetExtractor
from app.jobs.mdblist import MdbListExtractor
from app.jobs.omdb import OmdbExtractor
from app.jobs.tmdb import TmdbExtractor
from app.jobs.trakt import TraktExtractor
from app.models import Title, TitleRating


def test_imdb_extractor_ingests_tsv_streams(db_session: Session):
    ratings_tsv = (
        "tconst\taverageRating\tnumVotes\n"
        "tt0111161\t9.3\t2900000\n"
        "tt0903747\t9.5\t2100000\n"
        "tt9999999\t8.9\t200\n"
    )
    basics_tsv = (
        "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres\n"
        "tt0111161\tmovie\tThe Shawshank Redemption\tThe Shawshank Redemption\t0\t1994\t\\N\t142\tDrama\n"
        "tt0903747\ttvSeries\tBreaking Bad\tBreaking Bad\t0\t2008\t2013\t45\tCrime,Drama,Thriller\n"
        "tt9999999\tmovie\tLow Votes Movie\tLow Votes Movie\t0\t2020\t\\N\t90\tDrama\n"
    )

    extractor = ImdbDatasetExtractor()
    res = extractor.ingest_streams(
        db_session,
        io.StringIO(ratings_tsv),
        io.StringIO(basics_tsv),
        config={"min_votes": 1000, "title_types": ["movie", "tvSeries"], "max_titles": 100},
        log=lambda _msg: None,
    )

    assert res.items_created == 2
    assert res.items_processed == 2

    titles = db_session.scalars(select(Title)).all()
    assert len(titles) == 2
    shawshank = db_session.scalar(select(Title).where(Title.imdb_id == "tt0111161"))
    assert shawshank is not None
    assert shawshank.release_year == 1994
    assert [g.name for g in shawshank.genres] == ["Drama"]

    # Enrich shawshank with TMDb metadata, then re-run IMDb bulk upsert and verify metadata is preserved
    shawshank.pt_br_title = "Um Sonho de Liberdade"
    shawshank.streaming_providers = [{"name": "Max"}]
    db_session.commit()

    ratings_tsv_v2 = (
        "tconst\taverageRating\tnumVotes\n"
        "tt0111161\t9.4\t3000000\n"
        "tt0903747\t9.5\t2100000\n"
        "tt0468569\t9.0\t2800000\n"
    )
    basics_tsv_v2 = (
        "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres\n"
        "tt0111161\tmovie\tThe Shawshank Redemption\tThe Shawshank Redemption\t0\t1994\t\\N\t142\tDrama\n"
        "tt0111161\tmovie\tDuplicate Row Ignored\tDuplicate\t0\t1994\t\\N\t142\tDrama\n"
        "tt0903747\ttvSeries\tBreaking Bad\tBreaking Bad\t0\t2008\t2013\t45\tCrime,Drama,Thriller\n"
        "tt0468569\tmovie\tThe Dark Knight\tThe Dark Knight\t0\t2008\t\\N\t152\tAction,Crime,Drama\n"
    )
    res2 = extractor.ingest_streams(
        db_session,
        io.StringIO(ratings_tsv_v2),
        io.StringIO(basics_tsv_v2),
        config={"min_votes": 1000, "title_types": ["movie", "tvSeries"], "max_titles": 100},
        log=lambda _msg: None,
    )
    assert res2.items_processed == 3
    assert res2.items_created == 1
    assert res2.items_updated == 2

    db_session.expire_all()
    shawshank_after = db_session.scalar(select(Title).where(Title.imdb_id == "tt0111161"))
    assert shawshank_after is not None
    assert shawshank_after.imdb_rating == 9.4
    assert shawshank_after.imdb_votes == 3000000
    assert shawshank_after.pt_br_title == "Um Sonho de Liberdade"
    assert shawshank_after.streaming_providers == [{"name": "Max"}]


def test_multi_source_enrichment_payloads(db_session: Session):
    title = Title(
        imdb_id="tt0111161",
        title_type="movie",
        primary_title="The Shawshank Redemption",
        release_year=1994,
        imdb_votes=2_900_000,
        streaming_providers=[],
    )
    db_session.add(title)
    db_session.commit()

    # 1. TMDb enrichment
    TmdbExtractor().enrich_title_from_payload(
        db_session,
        title,
        find_data={
            "movie_results": [
                {
                    "id": 278,
                    "title": "Um Sonho de Liberdade",
                    "overview": "Dois homens presos criam um vínculo ao longo dos anos.",
                    "poster_path": "/poster.jpg",
                    "vote_average": 8.7,
                    "vote_count": 26000,
                }
            ]
        },
        providers_data={
            "results": {
                "BR": {
                    "flatrate": [{"provider_name": "Max", "logo_path": "/max.png"}]
                }
            }
        },
    )

    # 2. MDBList enrichment (RT Critics, RT Audience, Metacritic, Letterboxd)
    MdbListExtractor().ingest_payload(
        db_session,
        title,
        {
            "ratings": [
                {"source": "tomatoes", "value": 91, "score": 91, "votes": 140},
                {"source": "tomatoesaudience", "value": 98, "score": 98, "votes": 250000},
                {"source": "metacritic", "value": 82, "score": 82, "votes": 22},
                {"source": "letterboxd", "value": 4.55, "score": 91, "votes": 1200000},
            ]
        },
    )

    # 3. Trakt enrichment
    TraktExtractor().ingest_payload(
        db_session,
        title,
        [
            {
                "type": "movie",
                "movie": {
                    "rating": 8.85,
                    "votes": 52000,
                    "ids": {"slug": "the-shawshank-redemption-1994"},
                },
            }
        ],
    )

    # 4. OMDb fallback enrichment
    OmdbExtractor().ingest_payload(
        db_session,
        title,
        {
            "Response": "True",
            "Metascore": "82",
            "Ratings": [{"Source": "Rotten Tomatoes", "Value": "91%"}],
        },
    )
    db_session.commit()

    assert title.pt_br_title == "Um Sonho de Liberdade"
    assert title.streaming_providers[0]["name"] == "Max"

    ratings = {
        r.source_code: r.normalized_score
        for r in db_session.scalars(select(TitleRating).where(TitleRating.title_id == title.id)).all()
    }
    assert ratings["tmdb_rating"] == 8.7
    assert ratings["rt_critics"] == 9.1
    assert ratings["rt_audience"] == 9.8
    assert ratings["metacritic"] == 8.2
    assert ratings["letterboxd"] == 9.1
    assert ratings["trakt_rating"] == 8.85


def test_execute_job_run_updates_status_and_recalculates_rankings(db_session: Session, monkeypatch):
    from app.jobs.base import ExtractionResult
    from app.jobs.runner import enqueue_source_run, execute_job_run
    from app.models import DataSource, User, UserTitleRanking

    source = db_session.scalar(select(DataSource).where(DataSource.code == "imdb"))
    assert source is not None

    def fake_run(db, _config, log):
        log("Executando extrator simulado...")
        t = Title(
            imdb_id="tt0068646",
            title_type="movie",
            primary_title="The Godfather",
            release_year=1972,
            runtime_minutes=175,
            imdb_rating=9.2,
            imdb_votes=2_000_000,
            streaming_providers=[],
        )
        db.add(t)
        db.commit()
        return ExtractionResult(items_processed=1, items_created=1, items_updated=0)

    from app.jobs.registry import EXTRACTORS

    monkeypatch.setattr(EXTRACTORS["imdb"], "run", fake_run)

    run = enqueue_source_run(db_session, source, trigger_type="manual")
    finished = execute_job_run(run.id, db=db_session)

    assert finished is not None
    assert finished.status == "success"
    assert finished.items_created == 1
    assert "Executando extrator simulado" in (finished.log_output or "")

    admin = db_session.scalar(select(User).where(User.email == "viniciusmayer@gmail.com"))
    assert admin is not None
    ranking = db_session.scalar(
        select(UserTitleRanking).where(UserTitleRanking.user_id == admin.id)
    )
    assert ranking is not None
    assert ranking.score > 0


def test_tmdb_allows_same_tmdb_id_for_movie_and_tv_series(db_session: Session):
    """Regression test: TMDb movie 269 (Breathless) and TV series 269 (One Tree Hill) share ID 269."""
    movie = Title(
        imdb_id="tt0053472",
        title_type="movie",
        primary_title="Breathless",
        release_year=1960,
        streaming_providers=[],
    )
    series = Title(
        imdb_id="tt0368530",
        title_type="tvSeries",
        primary_title="One Tree Hill",
        release_year=2003,
        streaming_providers=[],
    )
    db_session.add_all([movie, series])
    db_session.commit()

    extractor = TmdbExtractor()
    extractor.enrich_title_from_payload(
        db_session,
        movie,
        find_data={
            "movie_results": [{"id": 269, "title": "Acossado", "vote_average": 7.6, "vote_count": 2000}]
        },
    )
    extractor.enrich_title_from_payload(
        db_session,
        series,
        find_data={
            "tv_results": [{"id": 269, "name": "Lances da Vida", "vote_average": 7.7, "vote_count": 1500}]
        },
    )
    db_session.commit()

    assert movie.tmdb_id == 269
    assert movie.pt_br_title == "Acossado"
    assert series.tmdb_id == 269
    assert series.pt_br_title == "Lances da Vida"


def test_mdblist_run_bulk_upserts_and_preserves_retry_on_503_and_stops_on_429(
    db_session: Session, monkeypatch
):
    import httpx
    from app.config import get_settings

    monkeypatch.setenv("MDBLIST_API_KEY", "test-mdblist-key")
    get_settings.cache_clear()

    t1 = Title(
        imdb_id="tt0000001",
        title_type="movie",
        primary_title="Movie One",
        imdb_votes=100_000,
        streaming_providers=[],
    )
    t2 = Title(
        imdb_id="tt0000002",
        title_type="movie",
        primary_title="Movie Two",
        imdb_votes=90_000,
        streaming_providers=[],
    )
    t3 = Title(
        imdb_id="tt0000003",
        title_type="movie",
        primary_title="Movie Three",
        imdb_votes=80_000,
        streaming_providers=[],
    )
    db_session.add_all([t1, t2, t3])
    db_session.commit()

    def fake_get(self, url, params=None, **kwargs):
        imdb_id = (params or {}).get("i")
        req = httpx.Request("GET", url, params=params)
        if imdb_id == "tt0000001":
            return httpx.Response(
                200,
                request=req,
                json={
                    "ratings": [
                        {"source": "tomatoes", "value": 88, "score": 88, "votes": 100},
                        {"source": "letterboxd", "value": 4.2, "score": 84, "votes": 5000},
                    ]
                },
            )
        if imdb_id == "tt0000002":
            return httpx.Response(503, request=req)
        return httpx.Response(429, request=req)

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    try:
        logs: list[str] = []
        res = MdbListExtractor().run(db_session, {"daily_limit": 10}, logs.append)
        assert res.partial is True
        assert res.items_processed == 1
        assert res.items_updated == 1

        db_session.expire_all()
        r1 = db_session.scalar(select(Title).where(Title.imdb_id == "tt0000001"))
        r2 = db_session.scalar(select(Title).where(Title.imdb_id == "tt0000002"))
        r3 = db_session.scalar(select(Title).where(Title.imdb_id == "tt0000003"))
        assert r1 is not None and r1.mdblist_fetched_at is not None
        assert r2 is not None and r2.mdblist_fetched_at is None
        assert r3 is not None and r3.mdblist_fetched_at is None

        ratings = {
            r.source_code: r.normalized_score
            for r in db_session.scalars(select(TitleRating).where(TitleRating.title_id == r1.id)).all()
        }
        assert ratings["rt_critics"] == 8.8
        assert ratings["letterboxd"] == 8.4
    finally:
        get_settings.cache_clear()


def test_trakt_run_stops_partially_on_http_420(db_session: Session, monkeypatch):
    import httpx
    from app.config import get_settings

    monkeypatch.setenv("TRAKT_CLIENT_ID", "test-trakt-id")
    get_settings.cache_clear()

    t1 = Title(
        imdb_id="tt1000001",
        title_type="movie",
        primary_title="Trakt One",
        imdb_votes=100_000,
        streaming_providers=[],
    )
    t2 = Title(
        imdb_id="tt1000002",
        title_type="movie",
        primary_title="Trakt Two",
        imdb_votes=90_000,
        streaming_providers=[],
    )
    t3 = Title(
        imdb_id="tt1000003",
        title_type="movie",
        primary_title="Trakt Three",
        imdb_votes=80_000,
        streaming_providers=[],
    )
    db_session.add_all([t1, t2, t3])
    db_session.commit()

    requested: list[str] = []

    def fake_get(self, url, params=None, **kwargs):
        requested.append(url)
        req = httpx.Request("GET", url, params=params)
        if url.endswith("tt1000001"):
            return httpx.Response(
                200,
                request=req,
                json=[
                    {
                        "type": "movie",
                        "movie": {"rating": 8.2, "votes": 1200, "ids": {"slug": "trakt-one"}},
                    }
                ],
            )
        return httpx.Response(420, request=req)

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    try:
        logs: list[str] = []
        res = TraktExtractor().run(db_session, {"batch_limit": 10}, logs.append)
        assert res.partial is True
        assert res.items_processed == 1
        assert res.items_updated == 1
        assert len(requested) == 2
        assert not any(url.endswith("tt1000003") for url in requested)

        db_session.expire_all()
        r1 = db_session.scalar(select(Title).where(Title.imdb_id == "tt1000001"))
        r2 = db_session.scalar(select(Title).where(Title.imdb_id == "tt1000002"))
        r3 = db_session.scalar(select(Title).where(Title.imdb_id == "tt1000003"))
        assert r1 is not None and r1.trakt_fetched_at is not None
        assert r2 is not None and r2.trakt_fetched_at is None
        assert r3 is not None and r3.trakt_fetched_at is None

        rating = db_session.scalar(select(TitleRating).where(TitleRating.title_id == r1.id))
        assert rating is not None
        assert rating.source_code == "trakt_rating"
        assert rating.normalized_score == 8.2
    finally:
        get_settings.cache_clear()

