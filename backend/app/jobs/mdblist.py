from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import nullsfirst, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.jobs.base import (
    BaseSourceExtractor,
    ExtractionResult,
    LogFn,
    sanitize_http_url,
    sanitize_log_text,
    upsert_title_rating,
)
from app.models import Title, utcnow

MDBLIST_API_URL = "https://mdblist.com/api/"

SOURCE_MAPPING: dict[str, tuple[str, str]] = {
    "tomatoes": ("rt_critics", "100"),
    "tomatoesaudience": ("rt_audience", "100"),
    "popcorn": ("rt_audience", "100"),
    "metacritic": ("metacritic", "100"),
    "letterboxd": ("letterboxd", "5"),
    "trakt": ("trakt_rating", "100"),
    "tmdb": ("tmdb_rating", "100"),
}


class MdbListExtractor(BaseSourceExtractor):
    """
    Fetches Rotten Tomatoes (Critics + Audience), Metacritic, Letterboxd and Trakt scores
    in a single API call per title via MDBList (free tier: up to 1,000 req/day).
    """

    code = "mdblist"

    def is_api_key_configured(self) -> bool:
        return bool(get_settings().mdblist_api_key)

    def _select_candidates(self, db: Session, daily_limit: int, refresh_after_days: int) -> list[Title]:
        stale_cutoff = utcnow() - timedelta(days=refresh_after_days)
        stmt = (
            select(Title)
            .where(or_(Title.mdblist_fetched_at.is_(None), Title.mdblist_fetched_at < stale_cutoff))
            .order_by(nullsfirst(Title.mdblist_fetched_at.asc()), Title.imdb_votes.desc().nullslast())
            .limit(daily_limit)
        )
        return list(db.scalars(stmt).all())

    def ingest_payload(self, db: Session, title: Title, payload: dict[str, Any]) -> int:
        ratings_written = 0
        ratings_list = payload.get("ratings") or []
        title.mdblist_fetched_at = utcnow()

        for entry in ratings_list:
            src_key = str(entry.get("source", "")).lower().strip()
            if src_key not in SOURCE_MAPPING:
                continue

            target_source, expected_scale = SOURCE_MAPPING[src_key]
            value = entry.get("value")
            score_100 = entry.get("score")
            votes = entry.get("votes")
            url = entry.get("url")

            if value is None and score_100 is None:
                continue

            try:
                if target_source == "letterboxd":
                    if value is not None and float(value) <= 5.0:
                        raw_val = float(value)
                        norm_val = raw_val * 2.0
                        scale = "5"
                    elif score_100 is not None:
                        raw_val = round(float(score_100) / 20.0, 2)
                        norm_val = float(score_100) / 10.0
                        scale = "5"
                    else:
                        continue
                elif target_source in ("rt_critics", "rt_audience", "metacritic"):
                    raw_val = float(value if value is not None else score_100)
                    if raw_val <= 0:
                        continue
                    norm_val = raw_val / 10.0
                    scale = "100"
                else:
                    # trakt / tmdb: value may be 0-100 or 0-10
                    raw_num = float(value if value is not None else score_100)
                    if raw_num <= 0:
                        continue
                    if raw_num > 10.0:
                        norm_val = raw_num / 10.0
                        raw_val = round(norm_val, 1)
                        scale = "10"
                    else:
                        raw_val = raw_num
                        norm_val = raw_num
                        scale = "10"
            except (TypeError, ValueError):
                continue

            upsert_title_rating(
                db,
                title_id=title.id,
                source_code=target_source,
                provider_code=self.code,
                raw_score=raw_val,
                raw_scale=scale,
                normalized_score=norm_val,
                vote_count=int(votes) if votes is not None else None,
                source_url=sanitize_http_url(url) if isinstance(url, str) else None,
            )
            ratings_written += 1

        return ratings_written

    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        api_key = get_settings().mdblist_api_key
        if not api_key:
            raise RuntimeError("MDBLIST_API_KEY não configurada no arquivo .env.")

        daily_limit = int(config.get("daily_limit", 900))
        refresh_after_days = int(config.get("refresh_after_days", 30))

        candidates = self._select_candidates(db, daily_limit, refresh_after_days)
        log(f"MDBList: selecionados {len(candidates)} títulos (limite diário configurado: {daily_limit}).")

        result = ExtractionResult()
        with httpx.Client(timeout=20.0, headers={"User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)"}) as client:
            for title in candidates:
                try:
                    resp = client.get(MDBLIST_API_URL, params={"apikey": api_key, "i": title.imdb_id})
                    if resp.status_code == 429:
                        log("MDBList: cota diária atingida (429), pausando até próxima execução.")
                        result.partial = True
                        break
                    resp.raise_for_status()
                    payload = resp.json()
                    if payload.get("response") is False:
                        err = str(payload.get("error", ""))
                        if "limit" in err.lower():
                            log(f"MDBList: limite atingido ({err}).")
                            result.partial = True
                            break
                        title.mdblist_fetched_at = utcnow()
                        result.items_processed += 1
                        continue

                    written = self.ingest_payload(db, title, payload)
                    result.items_processed += 1
                    if written > 0:
                        result.items_updated += 1
                except Exception as exc:
                    log(f"MDBList erro em {title.imdb_id}: {sanitize_log_text(exc)}")
                    title.mdblist_fetched_at = utcnow()
                    result.items_processed += 1

                if result.items_processed % 25 == 0:
                    db.commit()

        db.commit()
        log(f"MDBList concluído: {result.items_processed} processados, {result.items_updated} atualizados.")
        return result
