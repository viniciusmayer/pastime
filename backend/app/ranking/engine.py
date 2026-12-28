from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import Title, TitleRating, User, UserRankingConfig, UserTitleRanking, utcnow
from app.schemas import AttributeWeightConfig, RankingWeights
from app.seed import ensure_default_ranking_config

LEVEL_WEIGHTS: dict[str, float] = {
    "off": 0.0,
    "low": 1.0,
    "medium": 2.0,
    "high": 3.0,
}

RATING_ATTRIBUTES = (
    "imdb_rating",
    "rt_critics",
    "rt_audience",
    "metacritic",
    "letterboxd",
    "tmdb_rating",
    "trakt_rating",
)

RANKING_PRESETS: dict[str, dict[str, Any]] = {
    "balanced": {
        "label": "Equilibrado",
        "description": "Combina todas as principais fontes de avaliação com leve preferência por clássicos e consenso.",
        "min_votes_filter": 1000,
        "weights": RankingWeights().model_dump(),
    },
    "classic_cinephile": {
        "label": "Cinéfilo & Clássicos",
        "description": "Prioriza obras mais antigas, Letterboxd, Metacritic e IMDb.",
        "min_votes_filter": 5000,
        "weights": RankingWeights(
            imdb_rating=AttributeWeightConfig(level="high"),
            rt_critics=AttributeWeightConfig(level="medium"),
            rt_audience=AttributeWeightConfig(level="low"),
            metacritic=AttributeWeightConfig(level="high"),
            letterboxd=AttributeWeightConfig(level="high"),
            tmdb_rating=AttributeWeightConfig(level="off"),
            trakt_rating=AttributeWeightConfig(level="off"),
            votes=AttributeWeightConfig(level="medium", direction="desc"),
            release_year=AttributeWeightConfig(level="high", direction="asc"),
            runtime_minutes=AttributeWeightConfig(level="off", direction="asc"),
        ).model_dump(),
    },
    "critics_consensus": {
        "label": "Consenso da Crítica",
        "description": "Dá peso máximo ao Rotten Tomatoes (Críticos) e Metacritic.",
        "min_votes_filter": 2000,
        "weights": RankingWeights(
            imdb_rating=AttributeWeightConfig(level="medium"),
            rt_critics=AttributeWeightConfig(level="high"),
            rt_audience=AttributeWeightConfig(level="low"),
            metacritic=AttributeWeightConfig(level="high"),
            letterboxd=AttributeWeightConfig(level="medium"),
            tmdb_rating=AttributeWeightConfig(level="off"),
            trakt_rating=AttributeWeightConfig(level="off"),
            votes=AttributeWeightConfig(level="low", direction="desc"),
            release_year=AttributeWeightConfig(level="off", direction="desc"),
            runtime_minutes=AttributeWeightConfig(level="off", direction="asc"),
        ).model_dump(),
    },
    "popular_modern": {
        "label": "Populares & Recentes",
        "description": "Prioriza grandes sucessos recentes, alto volume de votos, público do RT e Trakt.",
        "min_votes_filter": 10000,
        "weights": RankingWeights(
            imdb_rating=AttributeWeightConfig(level="high"),
            rt_critics=AttributeWeightConfig(level="low"),
            rt_audience=AttributeWeightConfig(level="high"),
            metacritic=AttributeWeightConfig(level="low"),
            letterboxd=AttributeWeightConfig(level="low"),
            tmdb_rating=AttributeWeightConfig(level="medium"),
            trakt_rating=AttributeWeightConfig(level="high"),
            votes=AttributeWeightConfig(level="high", direction="desc"),
            release_year=AttributeWeightConfig(level="medium", direction="desc"),
            runtime_minutes=AttributeWeightConfig(level="off", direction="asc"),
        ).model_dump(),
    },
}


@dataclass
class CatalogBounds:
    log_votes_min: float
    log_votes_max: float
    log_awards_min: float
    log_awards_max: float
    year_min: float
    year_max: float
    runtime_min: float
    runtime_max: float


def _awards_log_value(awards_wins: int | None, awards_nominations: int | None) -> float | None:
    if awards_wins is None and awards_nominations is None:
        return None
    points = max(0, int(awards_wins or 0)) * 2.0 + max(0, int(awards_nominations or 0)) * 1.0
    return math.log10(1.0 + points)


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    k = (len(sorted_values) - 1) * pct
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_values[int(k)]
    return sorted_values[f] * (c - k) + sorted_values[c] * (k - f)


def _rescale(value: float, low: float, high: float, invert: bool = False) -> float:
    if high <= low:
        norm = 5.0
    else:
        norm = ((value - low) / (high - low)) * 10.0
        norm = max(0.0, min(10.0, norm))
    if invert:
        norm = 10.0 - norm
    return round(norm, 3)


def _compute_bounds_from_values(
    votes_list: list[int],
    awards_log_list: list[float],
    years_list: list[int],
    runtimes_list: list[int],
) -> CatalogBounds:
    log_votes = sorted(math.log10(max(1, v)) for v in votes_list if v > 0)
    log_awards = sorted(awards_log_list)
    years = sorted(float(y) for y in years_list)
    runtimes = sorted(float(rt) for rt in runtimes_list if rt > 0)

    return CatalogBounds(
        log_votes_min=log_votes[0] if log_votes else 0.0,
        log_votes_max=log_votes[-1] if log_votes else 6.0,
        log_awards_min=log_awards[0] if log_awards else 0.0,
        log_awards_max=log_awards[-1] if log_awards else 2.5,
        year_min=_percentile(years, 0.01) if len(years) >= 20 else (years[0] if years else 1950.0),
        year_max=_percentile(years, 0.99) if len(years) >= 20 else (years[-1] if years else 2026.0),
        runtime_min=_percentile(runtimes, 0.01) if len(runtimes) >= 20 else (runtimes[0] if runtimes else 30.0),
        runtime_max=_percentile(runtimes, 0.99) if len(runtimes) >= 20 else (runtimes[-1] if runtimes else 180.0),
    )


def compute_catalog_bounds(titles: list[Title]) -> CatalogBounds:
    awards_logs = [
        val
        for t in titles
        if (val := _awards_log_value(t.awards_wins, t.awards_nominations)) is not None
    ]
    return _compute_bounds_from_values(
        votes_list=[t.imdb_votes for t in titles if t.imdb_votes is not None and t.imdb_votes > 0],
        awards_log_list=awards_logs,
        years_list=[t.release_year for t in titles if t.release_year is not None],
        runtimes_list=[t.runtime_minutes for t in titles if t.runtime_minutes is not None and t.runtime_minutes > 0],
    )


def _score_title_values(
    *,
    imdb_rating: float | None,
    imdb_votes: int | None,
    awards_wins: int | None,
    awards_nominations: int | None,
    release_year: int | None,
    runtime_minutes: int | None,
    rating_map: dict[str, float],
    weights: RankingWeights,
    bounds: CatalogBounds,
) -> tuple[float, int, dict[str, Any]]:
    if "imdb_rating" not in rating_map and imdb_rating is not None:
        rating_map = {**rating_map, "imdb_rating": float(imdb_rating)}

    weighted_sum = 0.0
    total_weight = 0.0
    sources_matched = 0
    breakdown: dict[str, Any] = {}

    # 1. Rating sources
    for attr in RATING_ATTRIBUTES:
        cfg: AttributeWeightConfig = getattr(weights, attr)
        w = LEVEL_WEIGHTS.get(cfg.level, 0.0)
        if w <= 0.0:
            continue
        val = rating_map.get(attr)
        if val is None:
            continue
        norm = max(0.0, min(10.0, float(val)))
        weighted_sum += norm * w
        total_weight += w
        sources_matched += 1
        breakdown[attr] = {
            "normalized": round(norm, 2),
            "weight": w,
            "level": cfg.level,
        }

    # 2. Votes (log-scaled)
    votes_cfg = weights.votes
    votes_w = LEVEL_WEIGHTS.get(votes_cfg.level, 0.0)
    if votes_w > 0.0 and imdb_votes is not None and imdb_votes > 0:
        invert_votes = votes_cfg.direction == "asc"
        norm_votes = _rescale(
            math.log10(imdb_votes),
            bounds.log_votes_min,
            bounds.log_votes_max,
            invert=invert_votes,
        )
        weighted_sum += norm_votes * votes_w
        total_weight += votes_w
        breakdown["votes"] = {
            "normalized": round(norm_votes, 2),
            "weight": votes_w,
            "level": votes_cfg.level,
            "direction": votes_cfg.direction or "desc",
        }

    # 2b. Awards & Nominations (log-scaled: wins weighted 2x, nominations 1x)
    awards_cfg = weights.awards
    awards_w = LEVEL_WEIGHTS.get(awards_cfg.level, 0.0)
    awards_log = _awards_log_value(awards_wins, awards_nominations)
    if awards_w > 0.0 and awards_log is not None:
        invert_awards = awards_cfg.direction == "asc"
        norm_awards = _rescale(
            awards_log,
            bounds.log_awards_min,
            bounds.log_awards_max,
            invert=invert_awards,
        )
        weighted_sum += norm_awards * awards_w
        total_weight += awards_w
        breakdown["awards"] = {
            "normalized": round(norm_awards, 2),
            "weight": awards_w,
            "level": awards_cfg.level,
            "direction": awards_cfg.direction or "desc",
        }

    # 3. Release year
    year_cfg = weights.release_year
    year_w = LEVEL_WEIGHTS.get(year_cfg.level, 0.0)
    if year_w > 0.0 and release_year is not None:
        invert_year = year_cfg.direction == "asc"  # asc = older is better
        norm_year = _rescale(
            float(release_year),
            bounds.year_min,
            bounds.year_max,
            invert=invert_year,
        )
        weighted_sum += norm_year * year_w
        total_weight += year_w
        breakdown["release_year"] = {
            "normalized": round(norm_year, 2),
            "weight": year_w,
            "level": year_cfg.level,
            "direction": year_cfg.direction or "asc",
        }

    # 4. Runtime minutes
    rt_cfg = weights.runtime_minutes
    rt_w = LEVEL_WEIGHTS.get(rt_cfg.level, 0.0)
    if rt_w > 0.0 and runtime_minutes is not None and runtime_minutes > 0:
        invert_rt = rt_cfg.direction == "asc"  # asc = shorter is better
        norm_rt = _rescale(
            float(runtime_minutes),
            bounds.runtime_min,
            bounds.runtime_max,
            invert=invert_rt,
        )
        weighted_sum += norm_rt * rt_w
        total_weight += rt_w
        breakdown["runtime_minutes"] = {
            "normalized": round(norm_rt, 2),
            "weight": rt_w,
            "level": rt_cfg.level,
            "direction": rt_cfg.direction or "asc",
        }

    if total_weight <= 0.0:
        return 0.0, sources_matched, breakdown

    final_score = round(weighted_sum / total_weight, 2)
    return final_score, sources_matched, breakdown


def score_single_title(
    title: Title,
    weights: RankingWeights,
    bounds: CatalogBounds,
) -> tuple[float, int, dict[str, Any]]:
    """
    Computes a 0.00-10.00 personalized score for one title.
    Missing rating sources are gracefully omitted from the denominator rather than penalizing the title.
    """
    rating_map = {r.source_code: r.normalized_score for r in title.ratings}
    return _score_title_values(
        imdb_rating=title.imdb_rating,
        imdb_votes=title.imdb_votes,
        awards_wins=title.awards_wins,
        awards_nominations=title.awards_nominations,
        release_year=title.release_year,
        runtime_minutes=title.runtime_minutes,
        rating_map=rating_map,
        weights=weights,
        bounds=bounds,
    )


def _dialect_insert(db: Session, model: Any):
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        return pg_insert(model)
    if dialect == "sqlite":
        return sqlite_insert(model)
    raise RuntimeError(f"Dialeto SQL não suportado para bulk upsert: {dialect}")


def recalculate_user_ranking(db: Session, user: User) -> tuple[int, int]:
    """
    Recalculates `user_title_ranking` for a specific user based on their saved `UserRankingConfig`.
    Uses lightweight column queries + chunked bulk upserts for fast, low-memory execution on 50k+ titles.
    Returns `(titles_ranked, duration_ms)`.
    """
    start = time.perf_counter()
    cfg = ensure_default_ranking_config(db, user)
    weights = RankingWeights.model_validate(cfg.weights_json or {})
    min_votes = cfg.min_votes_filter or 0

    stmt = select(
        Title.id,
        Title.imdb_rating,
        Title.imdb_votes,
        Title.awards_wins,
        Title.awards_nominations,
        Title.release_year,
        Title.runtime_minutes,
    )
    if min_votes > 0:
        stmt = stmt.where((Title.imdb_votes >= min_votes) | (Title.imdb_votes.is_(None)))
    title_rows = db.execute(stmt).all()

    if not title_rows:
        db.execute(delete(UserTitleRanking).where(UserTitleRanking.user_id == user.id))
        db.commit()
        return 0, int((time.perf_counter() - start) * 1000)

    eligible_ids: set[int] = {row[0] for row in title_rows}

    ratings_by_title: dict[int, dict[str, float]] = {}
    for tid, src_code, norm_score in db.execute(
        select(TitleRating.title_id, TitleRating.source_code, TitleRating.normalized_score)
    ).all():
        if tid in eligible_ids:
            ratings_by_title.setdefault(tid, {})[src_code] = float(norm_score)

    awards_logs = [
        val
        for row in title_rows
        if (val := _awards_log_value(row[3], row[4])) is not None
    ]
    bounds = _compute_bounds_from_values(
        votes_list=[row[2] for row in title_rows if row[2] is not None and row[2] > 0],
        awards_log_list=awards_logs,
        years_list=[row[5] for row in title_rows if row[5] is not None],
        runtimes_list=[row[6] for row in title_rows if row[6] is not None and row[6] > 0],
    )

    existing_scores: dict[int, float] = {
        tid: float(score)
        for tid, score in db.execute(
            select(UserTitleRanking.title_id, UserTitleRanking.score).where(
                UserTitleRanking.user_id == user.id
            )
        ).all()
    }

    now = utcnow()
    upsert_rows: list[dict[str, Any]] = []
    for tid, imdb_rating, imdb_votes, awards_wins, awards_nominations, release_year, runtime_minutes in title_rows:
        score, sources_matched, breakdown = _score_title_values(
            imdb_rating=imdb_rating,
            imdb_votes=imdb_votes,
            awards_wins=awards_wins,
            awards_nominations=awards_nominations,
            release_year=release_year,
            runtime_minutes=runtime_minutes,
            rating_map=ratings_by_title.get(tid, {}),
            weights=weights,
            bounds=bounds,
        )
        prev = existing_scores.get(tid)
        upsert_rows.append(
            {
                "user_id": user.id,
                "title_id": tid,
                "score": score,
                "previous_score": prev,
                "score_delta": round(score - prev, 2) if prev is not None else None,
                "sources_matched": sources_matched,
                "breakdown_json": breakdown,
                "calculated_at": now,
            }
        )

    dialect = db.get_bind().dialect.name
    chunk_size = 1000 if dialect == "postgresql" else 50
    for chunk_num, idx in enumerate(range(0, len(upsert_rows), chunk_size), start=1):
        chunk = upsert_rows[idx : idx + chunk_size]
        ins = _dialect_insert(db, UserTitleRanking).values(chunk)
        db.execute(
            ins.on_conflict_do_update(
                index_elements=["user_id", "title_id"],
                set_={
                    "score": ins.excluded.score,
                    "previous_score": ins.excluded.previous_score,
                    "score_delta": ins.excluded.score_delta,
                    "sources_matched": ins.excluded.sources_matched,
                    "breakdown_json": ins.excluded.breakdown_json,
                    "calculated_at": ins.excluded.calculated_at,
                },
            )
        )
        if dialect == "postgresql" and chunk_num % 10 == 0:
            db.commit()

    # Delete stale rows for titles filtered out by min_votes_filter (in chunks)
    stale_ids = [tid for tid in existing_scores.keys() if tid not in eligible_ids]
    for idx in range(0, len(stale_ids), 500):
        db.execute(
            delete(UserTitleRanking).where(
                UserTitleRanking.user_id == user.id,
                UserTitleRanking.title_id.in_(stale_ids[idx : idx + 500]),
            )
        )

    db.commit()
    duration_ms = int((time.perf_counter() - start) * 1000)
    return len(title_rows), duration_ms


def recalculate_all_users_rankings(db: Session) -> int:
    users = list(db.scalars(select(User).where(User.is_active.is_(True))).all())
    for user in users:
        recalculate_user_ranking(db, user)
    return len(users)
