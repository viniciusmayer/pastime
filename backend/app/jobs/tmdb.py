from __future__ import annotations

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
        movie_results = find_data.get("movie_results") or []
        tv_results = find_data.get("tv_results") or []

        media_type = "movie" if movie_results else ("tv" if tv_results else None)
        entry = movie_results[0] if movie_results else (tv_results[0] if tv_results else None)

        title.tmdb_fetched_at = utcnow()
        if not entry or not media_type:
            return False

        tmdb_id = entry.get("id")
        if tmdb_id:
            # Avoid unique constraint collision if another title already owns tmdb_id
            conflict = db.scalar(select(Title).where(Title.tmdb_id == tmdb_id, Title.id != title.id))
            if conflict is None:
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
        log(f"TMDb: selecionados {len(candidates)} títulos para enriquecimento.")

        result = ExtractionResult()
        with httpx.Client(timeout=20.0, headers={"User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)"}) as client:
            for title in candidates:
                try:
                    resp = client.get(
                        f"{TMDB_API_BASE}/find/{title.imdb_id}",
                        params={
                            "api_key": api_key,
                            "external_source": "imdb_id",
                            "language": language,
                        },
                    )
                    if resp.status_code == 429:
                        log("TMDb: rate limit atingido (429), encerrando lote parcialmente.")
                        result.partial = True
                        break
                    resp.raise_for_status()
                    find_data = resp.json()

                    providers_data = None
                    movie_res = find_data.get("movie_results") or []
                    tv_res = find_data.get("tv_results") or []
                    if movie_res and movie_res[0].get("id"):
                        p_resp = client.get(
                            f"{TMDB_API_BASE}/movie/{movie_res[0]['id']}/watch/providers",
                            params={"api_key": api_key},
                        )
                        if p_resp.status_code == 200:
                            providers_data = p_resp.json()
                    elif tv_res and tv_res[0].get("id"):
                        p_resp = client.get(
                            f"{TMDB_API_BASE}/tv/{tv_res[0]['id']}/watch/providers",
                            params={"api_key": api_key},
                        )
                        if p_resp.status_code == 200:
                            providers_data = p_resp.json()

                    enriched = self.enrich_title_from_payload(
                        db, title, find_data, providers_data=providers_data, watch_region=watch_region
                    )
                    result.items_processed += 1
                    if enriched:
                        result.items_updated += 1
                except Exception as exc:
                    log(f"TMDb erro em {title.imdb_id}: {sanitize_log_text(exc)}")
                    title.tmdb_fetched_at = utcnow()
                    result.items_processed += 1

                if result.items_processed % 25 == 0:
                    db.commit()

        db.commit()
        log(f"TMDb concluído: {result.items_processed} processados, {result.items_updated} enriquecidos.")
        return result
