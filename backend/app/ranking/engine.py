from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.models import Title, User, UserRankingConfig, UserTitleRanking, utcnow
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
    year_min: float
    year_max: float
    runtime_min: float
    runtime_max: float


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


def compute_catalog_bounds(titles: list[Title]) -> CatalogBounds:
    log_votes = sorted(
        math.log10(max(1, t.imdb_votes))
        for t in titles
        if t.imdb_votes is not None and t.imdb_votes > 0
    )
    years = sorted(float(t.release_year) for t in titles if t.release_year is not None)
    runtimes = sorted(
        float(t.runtime_minutes)
        for t in titles
        if t.runtime_minutes is not None and t.runtime_minutes > 0
    )

    return CatalogBounds(
        log_votes_min=log_votes[0] if log_votes else 0.0,
        log_votes_max=log_votes[-1] if log_votes else 6.0,
        year_min=_percentile(years, 0.01) if len(years) >= 20 else (years[0] if years else 1950.0),
        year_max=_percentile(years, 0.99) if len(years) >= 20 else (years[-1] if years else 2026.0),
        runtime_min=_percentile(runtimes, 0.01) if len(runtimes) >= 20 else (runtimes[0] if runtimes else 30.0),
        runtime_max=_percentile(runtimes, 0.99) if len(runtimes) >= 20 else (runtimes[-1] if runtimes else 180.0),
    )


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
    if "imdb_rating" not in rating_map and title.imdb_rating is not None:
        rating_map["imdb_rating"] = float(title.imdb_rating)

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
    if votes_w > 0.0 and title.imdb_votes is not None and title.imdb_votes > 0:
        invert_votes = votes_cfg.direction == "asc"
        norm_votes = _rescale(
            math.log10(title.imdb_votes),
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

    # 3. Release year
    year_cfg = weights.release_year
    year_w = LEVEL_WEIGHTS.get(year_cfg.level, 0.0)
    if year_w > 0.0 and title.release_year is not None:
        invert_year = year_cfg.direction == "asc"  # asc = older is better
        norm_year = _rescale(
            float(title.release_year),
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
    if rt_w > 0.0 and title.runtime_minutes is not None and title.runtime_minutes > 0:
        invert_rt = rt_cfg.direction == "asc"  # asc = shorter is better
        norm_rt = _rescale(
            float(title.runtime_minutes),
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


def recalculate_user_ranking(db: Session, user: User) -> tuple[int, int]:
    """
    Recalculates `user_title_ranking` for a specific user based on their saved `UserRankingConfig`.
    Returns `(titles_ranked, duration_ms)`.
    """
    start = time.perf_counter()
    cfg = ensure_default_ranking_config(db, user)
    weights = RankingWeights.model_validate(cfg.weights_json or {})
    min_votes = cfg.min_votes_filter or 0

    stmt = select(Title).options(selectinload(Title.ratings))
    if min_votes > 0:
        stmt = stmt.where((Title.imdb_votes >= min_votes) | (Title.imdb_votes.is_(None)))
    titles = list(db.scalars(stmt).all())

    if not titles:
        db.execute(delete(UserTitleRanking).where(UserTitleRanking.user_id == user.id))
        db.commit()
        return 0, int((time.perf_counter() - start) * 1000)

    bounds = compute_catalog_bounds(titles)
    existing_map: dict[int, UserTitleRanking] = {
        row.title_id: row
        for row in db.scalars(select(UserTitleRanking).where(UserTitleRanking.user_id == user.id)).all()
    }

    now = utcnow()
    eligible_ids: set[int] = set()

    for title in titles:
        eligible_ids.add(title.id)
        score, sources_matched, breakdown = score_single_title(title, weights, bounds)
        existing = existing_map.get(title.id)
        if existing is None:
            db.add(
                UserTitleRanking(
                    user_id=user.id,
                    title_id=title.id,
                    score=score,
                    previous_score=None,
                    score_delta=None,
                    sources_matched=sources_matched,
                    breakdown_json=breakdown,
                    calculated_at=now,
                )
            )
        else:
            prev = existing.score
            existing.previous_score = prev
            existing.score = score
            existing.score_delta = round(score - prev, 2)
            existing.sources_matched = sources_matched
            existing.breakdown_json = breakdown
            existing.calculated_at = now

    # Delete stale rows for titles filtered out by min_votes_filter
    stale_ids = [tid for tid in existing_map.keys() if tid not in eligible_ids]
    if stale_ids:
        db.execute(
            delete(UserTitleRanking).where(
                UserTitleRanking.user_id == user.id,
                UserTitleRanking.title_id.in_(stale_ids),
            )
        )

    db.commit()
    duration_ms = int((time.perf_counter() - start) * 1000)
    return len(titles), duration_ms


def recalculate_all_users_rankings(db: Session) -> int:
    users = list(db.scalars(select(User).where(User.is_active.is_(True))).all())
    for user in users:
        recalculate_user_ranking(db, user)
    return len(users)
