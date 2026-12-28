from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import nullsfirst, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.jobs.base import BaseSourceExtractor, ExtractionResult, LogFn, sanitize_log_text, upsert_title_rating
from app.models import Title, utcnow

TMDB_API_BASE = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p"
TV_TITLE_TYPES = {"tvSeries", "tvMiniSeries"}


def _pick_tmdb_entry(
    find_data: dict[str, Any],
    title_type: str,
) -> tuple[str | None, dict[str, Any] | None]:
    movie_results = find_data.get("movie_results") or []
    tv_results = find_data.get("tv_results") or []

    if title_type in TV_TITLE_TYPES:
        if tv_results:
            return "tv", tv_results[0]
        if movie_results:
            return "movie", movie_results[0]
        return None, None

    if movie_results:
        return "movie", movie_results[0]
    if tv_results:
        return "tv", tv_results[0]
    return None, None


def _fetch_tmdb_for_title(
    client: httpx.Client,
    api_key: str,
    imdb_id: str,
    title_type: str,
    language: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, bool, str | None]:
    """Performs read-only HTTP calls to TMDb (safe to run in worker threads)."""
    try:
        resp = client.get(
            f"{TMDB_API_BASE}/find/{imdb_id}",
            params={
                "api_key": api_key,
                "external_source": "imdb_id",
                "language": language,
            },
        )
        if resp.status_code == 429:
            return None, None, True, None
        resp.raise_for_status()
        find_data = resp.json()

        media_type, entry = _pick_tmdb_entry(find_data, title_type)
        providers_data = None
        if media_type and entry and entry.get("id"):
            p_resp = client.get(
                f"{TMDB_API_BASE}/{media_type}/{entry['id']}/watch/providers",
                params={"api_key": api_key},
            )
            if p_resp.status_code == 429:
                return find_data, None, True, None
            if p_resp.status_code == 200:
                providers_data = p_resp.json()

        return find_data, providers_data, False, None
    except Exception as exc:
        return None, None, False, sanitize_log_text(exc)


class TmdbExtractor(BaseSourceExtractor):
    """Enriches titles with posters, PT-BR metadata, streaming providers (JustWatch) and TMDb ratings."""

    code = "tmdb"

    def is_api_key_configured(self) -> bool:
        return bool(get_settings().tmdb_api_key)

    def _select_candidates(self, db: Session, batch_limit: int, refresh_after_days: int) -> list[Title]:
        stale_cutoff = utcnow() - timedelta(days=refresh_after_days)
        stmt = (
            select(Title)
            .where(or_(Title.tmdb_fetched_at.is_(None), Title.tmdb_fetched_at < stale_cutoff))
            .order_by(nullsfirst(Title.tmdb_fetched_at.asc()), Title.imdb_votes.desc().nullslast())
            .limit(batch_limit)
        )
        return list(db.scalars(stmt).all())

    def enrich_title_from_payload(
        self,
        db: Session,
        title: Title,
        find_data: dict[str, Any],
        providers_data: dict[str, Any] | None = None,
        watch_region: str = "BR",
    ) -> bool:
        media_type, entry = _pick_tmdb_entry(find_data, title.title_type)

        title.tmdb_fetched_at = utcnow()
        if not entry or not media_type:
            return False

        tmdb_id = entry.get("id")
        if tmdb_id:
            title.tmdb_id = int(tmdb_id)

        localized_title = entry.get("title") or entry.get("name")
        if localized_title:
            title.pt_br_title = localized_title

        overview = entry.get("overview")
        if overview:
            title.overview = overview

        poster_path = entry.get("poster_path")
        if poster_path:
            title.poster_url = f"{TMDB_IMAGE_BASE}/w500{poster_path}"

        backdrop_path = entry.get("backdrop_path")
        if backdrop_path:
            title.backdrop_url = f"{TMDB_IMAGE_BASE}/w1280{backdrop_path}"

        if providers_data:
            region_info = (providers_data.get("results") or {}).get(watch_region) or {}
            flatrate = region_info.get("flatrate") or []
            title.streaming_providers = [
                {
                    "name": p.get("provider_name"),
                    "logo_url": f"{TMDB_IMAGE_BASE}/w92{p['logo_path']}" if p.get("logo_path") else None,
                    "type": "flatrate",
                }
                for p in flatrate
                if p.get("provider_name")
            ]

        vote_avg = entry.get("vote_average")
        vote_count = entry.get("vote_count")
        if vote_avg is not None and float(vote_avg) > 0:
            url_segment = "movie" if media_type == "movie" else "tv"
            upsert_title_rating(
                db,
                title_id=title.id,
                source_code="tmdb_rating",
                provider_code=self.code,
                raw_score=float(vote_avg),
                raw_scale="10",
                normalized_score=float(vote_avg),
                vote_count=int(vote_count) if vote_count is not None else None,
                source_url=f"https://www.themoviedb.org/{url_segment}/{tmdb_id}" if tmdb_id else None,
            )

        return True

    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        api_key = get_settings().tmdb_api_key
        if not api_key:
            raise RuntimeError("TMDB_API_KEY não configurada no arquivo .env.")

        batch_limit = int(config.get("batch_limit", 500))
        refresh_after_days = int(config.get("refresh_after_days", 30))
        language = str(config.get("language", "pt-BR"))
        watch_region = str(config.get("watch_region", "BR"))

        candidates = self._select_candidates(db, batch_limit, refresh_after_days)
        total = len(candidates)
        log(f"TMDb: selecionados {total} títulos para enriquecimento.")

        result = ExtractionResult()
        if total == 0:
            return result

        chunk_size = 25
        limits = httpx.Limits(max_connections=12, max_keepalive_connections=6)
        with (
            httpx.Client(
                timeout=20.0,
                limits=limits,
                headers={"User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)"},
            ) as client,
            ThreadPoolExecutor(max_workers=6) as pool,
        ):
            for start in range(0, total, chunk_size):
                chunk = candidates[start : start + chunk_size]
                futures = [
                    pool.submit(
                        _fetch_tmdb_for_title,
                        client,
                        api_key,
                        t.imdb_id,
                        t.title_type,
                        language,
                    )
                    for t in chunk
                ]

                rate_limited = False
                for title, fut in zip(chunk, futures):
                    find_data, providers_data, was_429, err_msg = fut.result()
                    if was_429:
                        log("TMDb: rate limit atingido (429), encerrando lote parcialmente.")
                        result.partial = True
                        rate_limited = True
                        break
                    if err_msg:
                        log(f"TMDb erro em {title.imdb_id}: {err_msg}")
                        title.tmdb_fetched_at = utcnow()
                        result.items_processed += 1
                        continue
                    if find_data is not None:
                        enriched = self.enrich_title_from_payload(
                            db, title, find_data, providers_data=providers_data, watch_region=watch_region
                        )
                        result.items_processed += 1
                        if enriched:
                            result.items_updated += 1

                db.commit()
                if rate_limited:
                    break

                if result.items_processed % 250 == 0 and result.items_processed < total:
                    log(
                        f"TMDb progresso: {result.items_processed}/{total} "
                        f"({result.items_updated} enriquecidos)..."
                    )

        log(f"TMDb concluído: {result.items_processed} processados, {result.items_updated} enriquecidos.")
        return result
