from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import nullsfirst, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.jobs.base import BaseSourceExtractor, ExtractionResult, LogFn, sanitize_log_text, upsert_title_rating
from app.models import Title, utcnow

OMDB_API_URL = "https://www.omdbapi.com/"


class OmdbExtractor(BaseSourceExtractor):
    """Fetches Rotten Tomatoes (Tomatometer) and Metacritic (Metascore) scores via OMDb API."""

    code = "omdb"

    def is_api_key_configured(self) -> bool:
        return bool(get_settings().omdb_api_key)

    def _select_candidates(self, db: Session, daily_limit: int, refresh_after_days: int) -> list[Title]:
        stale_cutoff = utcnow() - timedelta(days=refresh_after_days)
        stmt = (
            select(Title)
            .where(or_(Title.omdb_fetched_at.is_(None), Title.omdb_fetched_at < stale_cutoff))
            .order_by(nullsfirst(Title.omdb_fetched_at.asc()), Title.imdb_votes.desc().nullslast())
            .limit(daily_limit)
        )
        return list(db.scalars(stmt).all())

    def ingest_payload(self, db: Session, title: Title, payload: dict[str, Any]) -> int:
        title.omdb_fetched_at = utcnow()
        written = 0

        if payload.get("Response") != "True":
            return 0

        # Rotten Tomatoes from Ratings array
        for rating in payload.get("Ratings") or []:
            src = rating.get("Source", "")
            val = str(rating.get("Value", "")).strip()
            if src == "Rotten Tomatoes" and val.endswith("%"):
                try:
                    pct = float(val.rstrip("%"))
                    upsert_title_rating(
                        db,
                        title_id=title.id,
                        source_code="rt_critics",
                        provider_code=self.code,
                        raw_score=pct,
                        raw_scale="100",
                        normalized_score=pct / 10.0,
                    )
                    written += 1
                except ValueError:
                    pass
            elif src == "Metacritic" and "/" in val:
                try:
                    score = float(val.split("/")[0])
                    upsert_title_rating(
                        db,
                        title_id=title.id,
                        source_code="metacritic",
                        provider_code=self.code,
                        raw_score=score,
                        raw_scale="100",
                        normalized_score=score / 10.0,
                    )
                    written += 1
                except ValueError:
                    pass

        # Fallback Metascore field
        metascore = payload.get("Metascore")
        if metascore and metascore != "N/A":
            try:
                score = float(metascore)
                upsert_title_rating(
                    db,
                    title_id=title.id,
                    source_code="metacritic",
                    provider_code=self.code,
                    raw_score=score,
                    raw_scale="100",
                    normalized_score=score / 10.0,
                )
                written += 1
            except ValueError:
                pass

        return written

    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        api_key = get_settings().omdb_api_key
        if not api_key:
            raise RuntimeError("OMDB_API_KEY não configurada no arquivo .env.")

        daily_limit = int(config.get("daily_limit", 900))
        refresh_after_days = int(config.get("refresh_after_days", 45))

        candidates = self._select_candidates(db, daily_limit, refresh_after_days)
        log(f"OMDb: selecionados {len(candidates)} títulos.")

        result = ExtractionResult()
        with httpx.Client(timeout=20.0, headers={"User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)"}) as client:
            for title in candidates:
                try:
                    resp = client.get(OMDB_API_URL, params={"apikey": api_key, "i": title.imdb_id})
                    if resp.status_code in (401, 429):
                        log(f"OMDb: limite diário ou erro de chave ({resp.status_code}).")
                        result.partial = True
                        break
                    resp.raise_for_status()
                    payload = resp.json()
                    if "limit" in str(payload.get("Error", "")).lower():
                        log(f"OMDb: cota diária atingida ({payload.get('Error')}).")
                        result.partial = True
                        break

                    written = self.ingest_payload(db, title, payload)
                    result.items_processed += 1
                    if written > 0:
                        result.items_updated += 1
                except Exception as exc:
                    log(f"OMDb erro em {title.imdb_id}: {sanitize_log_text(exc)}")
                    title.omdb_fetched_at = utcnow()
                    result.items_processed += 1

                if result.items_processed % 25 == 0:
                    db.commit()

        db.commit()
        log(f"OMDb concluído: {result.items_processed} processados, {result.items_updated} atualizados.")
        return result
