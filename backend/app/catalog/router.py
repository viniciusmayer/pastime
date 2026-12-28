from __future__ import annotations

import math
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, bindparam, exists, false, func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.auth.deps import require_user
from app.database import get_db
from app.models import Genre, Title, TitleGenre, User, UserTitleRanking, UserTitleState, utcnow
from app.ranking.engine import recalculate_user_ranking
from app.schemas import (
    CatalogStatsOut,
    StreamingProviderStatOut,
    TitleListItemOut,
    TitleListResponse,
    TitleRatingOut,
    UserTitleStateOut,
    UserTitleStateUpdateIn,
)
from app.seed import ensure_default_ranking_config

router = APIRouter(prefix="/api", tags=["catalog"])


def _flatten_multi_param(values: list[str] | None) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not raw:
            continue
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
    return out


def _get_streaming_provider_stats(db: Session) -> list[StreamingProviderStatOut]:
    bind = db.get_bind()
    dialect = bind.dialect.name if bind is not None else ""
    if dialect == "postgresql":
        rows = db.execute(
            text(
                "SELECT elem->>'name' AS name, MAX(elem->>'logo_url') AS logo_url, COUNT(DISTINCT t.id) AS cnt "
                "FROM titles t, LATERAL jsonb_array_elements(t.streaming_providers::jsonb) AS elem "
                "WHERE jsonb_array_length(t.streaming_providers::jsonb) > 0 "
                "AND elem->>'name' IS NOT NULL AND elem->>'name' <> '' "
                "GROUP BY elem->>'name' "
                "ORDER BY cnt DESC, name ASC"
            )
        ).all()
        return [
            StreamingProviderStatOut(name=row[0], logo_url=row[1], count=int(row[2]))
            for row in rows
        ]

    # SQLite / generic fallback
    counts: dict[str, int] = {}
    logos: dict[str, str | None] = {}
    for providers in db.scalars(select(Title.streaming_providers)).all():
        if not providers:
            continue
        seen_in_title: set[str] = set()
        for sp in providers:
            if not isinstance(sp, dict):
                continue
            name = (sp.get("name") or "").strip()
            if not name or name in seen_in_title:
                continue
            seen_in_title.add(name)
            counts[name] = counts.get(name, 0) + 1
            if not logos.get(name) and sp.get("logo_url"):
                logos[name] = sp["logo_url"]
    return [
        StreamingProviderStatOut(name=name, logo_url=logos.get(name), count=cnt)
        for name, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    ]


def _serialize_title(
    title: Title,
    ranking: UserTitleRanking | None,
    state: UserTitleState | None,
) -> TitleListItemOut:
    return TitleListItemOut(
        id=title.id,
        imdb_id=title.imdb_id,
        tmdb_id=title.tmdb_id,
        title_type=title.title_type,
        primary_title=title.primary_title,
        original_title=title.original_title,
        pt_br_title=title.pt_br_title,
        release_year=title.release_year,
        end_year=title.end_year,
        runtime_minutes=title.runtime_minutes,
        overview=title.overview,
        poster_url=title.poster_url,
        streaming_providers=title.streaming_providers or [],
        imdb_votes=title.imdb_votes,
        awards_summary=title.awards_summary,
        awards_wins=title.awards_wins,
        awards_nominations=title.awards_nominations,
        genres=sorted([g.name for g in title.genres]),
        ratings=[
            TitleRatingOut(
                source_code=r.source_code,
                provider_code=r.provider_code,
                raw_score=r.raw_score,
                raw_scale=r.raw_scale,
                normalized_score=r.normalized_score,
                vote_count=r.vote_count,
                source_url=r.source_url,
                fetched_at=r.fetched_at,
            )
            for r in title.ratings
        ],
        user_score=ranking.score if ranking else None,
        score_delta=ranking.score_delta if ranking else None,
        sources_matched=ranking.sources_matched if ranking else 0,
        breakdown=ranking.breakdown_json if ranking else {},
        user_state=UserTitleStateOut(
            watched=state.watched if state else False,
            watchlist=state.watchlist if state else False,
            ignored=state.ignored if state else False,
            personal_rating=state.personal_rating if state else None,
            notes=state.notes if state else None,
            watched_at=state.watched_at if state else None,
        ),
    )


@router.get("/catalog/stats", response_model=CatalogStatsOut)
def get_catalog_stats(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    total_titles = db.scalar(select(func.count(Title.id))) or 0
    watched_count = (
        db.scalar(
            select(func.count(UserTitleState.title_id)).where(
                UserTitleState.user_id == user.id,
                UserTitleState.watched.is_(True),
            )
        )
        or 0
    )
    watchlist_count = (
        db.scalar(
            select(func.count(UserTitleState.title_id)).where(
                UserTitleState.user_id == user.id,
                UserTitleState.watchlist.is_(True),
                UserTitleState.watched.is_(False),
            )
        )
        or 0
    )
    ignored_count = (
        db.scalar(
            select(func.count(UserTitleState.title_id)).where(
                UserTitleState.user_id == user.id,
                UserTitleState.ignored.is_(True),
            )
        )
        or 0
    )
    genres = list(db.scalars(select(Genre.name).order_by(Genre.name.asc())).all())
    title_types = list(
        db.scalars(select(Title.title_type).distinct().order_by(Title.title_type.asc())).all()
    )
    streaming_providers = _get_streaming_provider_stats(db)
    cfg = ensure_default_ranking_config(db, user)
    db.commit()

    return CatalogStatsOut(
        total_titles=total_titles,
        watched_count=watched_count,
        watchlist_count=watchlist_count,
        ignored_count=ignored_count,
        genres=genres,
        title_types=title_types,
        streaming_providers=streaming_providers,
        user_streaming_providers=list(cfg.streaming_providers_json or []),
    )


@router.get("/titles", response_model=TitleListResponse)
def list_ranked_titles(
    status_filter: Literal["unwatched", "watched", "watchlist", "ignored", "all"] = Query(
        default="unwatched", alias="status"
    ),
    title_type: list[str] | None = Query(default=None),
    genre: list[str] | None = Query(default=None),
    genre_mode: Literal["or", "and"] = Query(default="or"),
    streaming_provider: list[str] | None = Query(default=None),
    my_streamings: bool = Query(default=False),
    awards: list[str] | None = Query(default=None),
    search: str | None = Query(default=None),
    year_from: int | None = Query(default=None),
    year_to: int | None = Query(default=None),
    min_score: float | None = Query(default=None, ge=0.0, le=10.0),
    max_score: float | None = Query(default=None, ge=0.0, le=10.0),
    sort: Literal[
        "score_desc", "score_delta_desc", "year_desc", "year_asc", "votes_desc", "awards_desc"
    ] = Query(default="score_desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=100),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    # Lazily compute rankings if catalog has titles but user hasn't been ranked yet
    user_rank_count = (
        db.scalar(select(func.count(UserTitleRanking.title_id)).where(UserTitleRanking.user_id == user.id))
        or 0
    )
    if user_rank_count == 0:
        total_catalog = db.scalar(select(func.count(Title.id))) or 0
        if total_catalog > 0:
            recalculate_user_ranking(db, user)

    base_stmt = (
        select(Title, UserTitleRanking, UserTitleState)
        .join(
            UserTitleRanking,
            and_(UserTitleRanking.title_id == Title.id, UserTitleRanking.user_id == user.id),
            isouter=True,
        )
        .join(
            UserTitleState,
            and_(UserTitleState.title_id == Title.id, UserTitleState.user_id == user.id),
            isouter=True,
        )
    )

    conditions = []

    if status_filter == "unwatched":
        conditions.append(or_(UserTitleState.watched.is_(None), UserTitleState.watched.is_(False)))
        conditions.append(or_(UserTitleState.ignored.is_(None), UserTitleState.ignored.is_(False)))
    elif status_filter == "watched":
        conditions.append(UserTitleState.watched.is_(True))
    elif status_filter == "watchlist":
        conditions.append(UserTitleState.watchlist.is_(True))
        conditions.append(or_(UserTitleState.watched.is_(None), UserTitleState.watched.is_(False)))
    elif status_filter == "ignored":
        conditions.append(UserTitleState.ignored.is_(True))

    selected_types = _flatten_multi_param(title_type)
    if selected_types:
        conditions.append(Title.title_type.in_(selected_types))

    selected_genres = _flatten_multi_param(genre)
    if selected_genres:
        if genre_mode == "and":
            for g_name in selected_genres:
                conditions.append(
                    exists(
                        select(1)
                        .select_from(TitleGenre)
                        .join(Genre, Genre.id == TitleGenre.genre_id)
                        .where(TitleGenre.title_id == Title.id, Genre.name == g_name)
                    )
                )
        else:
            conditions.append(
                exists(
                    select(1)
                    .select_from(TitleGenre)
                    .join(Genre, Genre.id == TitleGenre.genre_id)
                    .where(TitleGenre.title_id == Title.id, Genre.name.in_(selected_genres))
                )
            )

    selected_providers = _flatten_multi_param(streaming_provider)
    effective_providers = list(selected_providers)
    if my_streamings:
        cfg = ensure_default_ranking_config(db, user)
        for p in cfg.streaming_providers_json or []:
            if p and p not in effective_providers:
                effective_providers.append(p)

    if my_streamings or selected_providers:
        if not effective_providers:
            conditions.append(false())
        else:
            bind = db.get_bind()
            dialect = bind.dialect.name if bind is not None else ""
            if dialect == "postgresql":
                conditions.append(
                    text(
                        "EXISTS ("
                        "SELECT 1 FROM jsonb_array_elements(titles.streaming_providers::jsonb) AS sp "
                        "WHERE sp->>'name' IN :streaming_names"
                        ")"
                    ).bindparams(bindparam("streaming_names", value=effective_providers, expanding=True))
                )
            else:
                conditions.append(
                    text(
                        "EXISTS ("
                        "SELECT 1 FROM json_each(titles.streaming_providers) AS sp "
                        "WHERE json_extract(sp.value, '$.name') IN :streaming_names"
                        ")"
                    ).bindparams(bindparam("streaming_names", value=effective_providers, expanding=True))
                )

    selected_awards = {a.lower() for a in _flatten_multi_param(awards)}
    if "won" in selected_awards and "nominated" in selected_awards:
        conditions.append(or_(Title.awards_wins > 0, Title.awards_nominations > 0))
    elif "won" in selected_awards:
        conditions.append(Title.awards_wins > 0)
    elif "nominated" in selected_awards:
        conditions.append(Title.awards_nominations > 0)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                Title.primary_title.ilike(pattern),
                Title.pt_br_title.ilike(pattern),
                Title.original_title.ilike(pattern),
                Title.imdb_id.ilike(pattern),
            )
        )

    if year_from is not None:
        conditions.append(Title.release_year >= year_from)
    if year_to is not None:
        conditions.append(Title.release_year <= year_to)
    if min_score is not None:
        conditions.append(UserTitleRanking.score >= min_score)
    if max_score is not None:
        conditions.append(UserTitleRanking.score <= max_score)

    if conditions:
        base_stmt = base_stmt.where(and_(*conditions))

    count_stmt = select(func.count()).select_from(base_stmt.with_only_columns(Title.id).subquery())
    total = db.scalar(count_stmt) or 0
    total_pages = max(1, math.ceil(total / page_size))

    if sort == "score_delta_desc":
        order_clauses = [
            UserTitleRanking.score_delta.desc().nullslast(),
            UserTitleRanking.score.desc().nullslast(),
        ]
    elif sort == "year_desc":
        order_clauses = [Title.release_year.desc().nullslast(), UserTitleRanking.score.desc().nullslast()]
    elif sort == "year_asc":
        order_clauses = [Title.release_year.asc().nullslast(), UserTitleRanking.score.desc().nullslast()]
    elif sort == "votes_desc":
        order_clauses = [Title.imdb_votes.desc().nullslast(), UserTitleRanking.score.desc().nullslast()]
    elif sort == "awards_desc":
        order_clauses = [
            Title.awards_wins.desc().nullslast(),
            Title.awards_nominations.desc().nullslast(),
            UserTitleRanking.score.desc().nullslast(),
        ]
    else:
        order_clauses = [
            UserTitleRanking.score.desc().nullslast(),
            Title.imdb_votes.desc().nullslast(),
            Title.id.asc(),
        ]

    rows = db.execute(
        base_stmt.options(selectinload(Title.genres), selectinload(Title.ratings))
        .order_by(*order_clauses)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [_serialize_title(t, r, s) for (t, r, s) in rows]

    return TitleListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/titles/{title_id}", response_model=TitleListItemOut)
def get_title_detail(
    title_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    title = db.scalar(
        select(Title)
        .options(selectinload(Title.genres), selectinload(Title.ratings))
        .where(Title.id == title_id)
    )
    if title is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Título não encontrado.")

    ranking = db.scalar(
        select(UserTitleRanking).where(
            UserTitleRanking.user_id == user.id, UserTitleRanking.title_id == title_id
        )
    )
    state = db.scalar(
        select(UserTitleState).where(
            UserTitleState.user_id == user.id, UserTitleState.title_id == title_id
        )
    )
    return _serialize_title(title, ranking, state)


@router.put("/titles/{title_id}/state", response_model=UserTitleStateOut)
def update_user_title_state(
    title_id: int,
    payload: UserTitleStateUpdateIn,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    title_exists = db.scalar(select(Title.id).where(Title.id == title_id))
    if title_exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Título não encontrado.")

    state = db.scalar(
        select(UserTitleState).where(
            UserTitleState.user_id == user.id, UserTitleState.title_id == title_id
        )
    )
    if state is None:
        state = UserTitleState(user_id=user.id, title_id=title_id)
        db.add(state)

    if payload.watched is not None:
        state.watched = payload.watched
        if payload.watched:
            state.watched_at = utcnow()
            if payload.watchlist is None:
                state.watchlist = False
            if payload.ignored is None:
                state.ignored = False
        else:
            state.watched_at = None

    if payload.watchlist is not None:
        state.watchlist = payload.watchlist
        if payload.watchlist and payload.ignored is None:
            state.ignored = False

    if payload.ignored is not None:
        state.ignored = payload.ignored
        if payload.ignored and payload.watchlist is None:
            state.watchlist = False

    if payload.personal_rating is not None:
        state.personal_rating = payload.personal_rating

    if payload.notes is not None:
        state.notes = payload.notes

    state.updated_at = utcnow()
    db.commit()
    db.refresh(state)

    return UserTitleStateOut(
        watched=state.watched,
        watchlist=state.watchlist,
        ignored=state.ignored,
        personal_rating=state.personal_rating,
        notes=state.notes,
        watched_at=state.watched_at,
    )
