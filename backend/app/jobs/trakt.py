from __future__ import annotations

from datetime import timedelta
import re
from typing import Any

import httpx
from sqlalchemy import nullsfirst, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.jobs.base import BaseSourceExtractor, ExtractionResult, LogFn, sanitize_log_text, upsert_title_rating
from app.models import Title, utcnow

TRAKT_API_BASE = "https://api.trakt.tv"
_SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


class TraktExtractor(BaseSourceExtractor):
    """Fetches Trakt community ratings and vote counts via official Trakt v2 API."""

    code = "trakt"

    def is_api_key_configured(self) -> bool:
        return bool(get_settings().trakt_client_id)

    def _select_candidates(self, db: Session, batch_limit: int, refresh_after_days: int) -> list[Title]:
        stale_cutoff = utcnow() - timedelta(days=refresh_after_days)
        stmt = (
            select(Title)
            .where(or_(Title.trakt_fetched_at.is_(None), Title.trakt_fetched_at < stale_cutoff))
            .order_by(nullsfirst(Title.trakt_fetched_at.asc()), Title.imdb_votes.desc().nullslast())
            .limit(batch_limit)
        )
        return list(db.scalars(stmt).all())

    def ingest_payload(self, db: Session, title: Title, results: list[dict[str, Any]]) -> bool:
        title.trakt_fetched_at = utcnow()
        if not results:
            return False

        entry = results[0]
        item_type = entry.get("type")
        media = entry.get("movie") or entry.get("show")
        if not media:
            return False

        rating = media.get("rating")
        votes = media.get("votes")
        slug = (media.get("ids") or {}).get("slug")
        if rating is None or float(rating) <= 0:
            return False

        url_kind = "movies" if item_type == "movie" else "shows"
        safe_slug = str(slug) if isinstance(slug, str) and _SAFE_SLUG_RE.match(slug) else None
        upsert_title_rating(
            db,
            title_id=title.id,
            source_code="trakt_rating",
            provider_code=self.code,
            raw_score=round(float(rating), 2),
            raw_scale="10",
            normalized_score=float(rating),
            vote_count=int(votes) if votes is not None else None,
            source_url=f"https://trakt.tv/{url_kind}/{safe_slug}" if safe_slug else None,
        )
        return True

    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        client_id = get_settings().trakt_client_id
        if not client_id:
            raise RuntimeError("TRAKT_CLIENT_ID não configurada no arquivo .env.")

        batch_limit = int(config.get("batch_limit", 500))
        refresh_after_days = int(config.get("refresh_after_days", 30))

        candidates = self._select_candidates(db, batch_limit, refresh_after_days)
        log(f"Trakt: selecionados {len(candidates)} títulos.")

        headers = {
            "Content-Type": "application/json",
            "trakt-api-version": "2",
            "trakt-api-key": client_id,
            "User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)",
        }
        result = ExtractionResult()
        with httpx.Client(timeout=20.0, headers=headers) as client:
            for title in candidates:
                try:
                    resp = client.get(
                        f"{TRAKT_API_BASE}/search/imdb/{title.imdb_id}",
                        params={"extended": "full"},
                    )
                    if resp.status_code == 429:
                        log("Trakt: rate limit atingido (429), encerrando lote parcialmente.")
                        result.partial = True
                        break
                    resp.raise_for_status()
                    enriched = self.ingest_payload(db, title, resp.json())
                    result.items_processed += 1
                    if enriched:
                        result.items_updated += 1
                except Exception as exc:
                    log(f"Trakt erro em {title.imdb_id}: {sanitize_log_text(exc)}")
                    title.trakt_fetched_at = utcnow()
                    result.items_processed += 1

                if result.items_processed % 25 == 0:
                    db.commit()

        db.commit()
        log(f"Trakt concluído: {result.items_processed} processados, {result.items_updated} atualizados.")
        return result
