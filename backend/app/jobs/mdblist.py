from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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
    bulk_upsert_title_ratings,
    sanitize_http_url,
    sanitize_log_text,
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


def parse_mdblist_ratings(
    title_id: int,
    payload: dict[str, Any],
    provider_code: str = "mdblist",
) -> list[dict[str, Any]]:
    """Parses MDBList `ratings` payload into normalized rows ready for `bulk_upsert_title_ratings`."""
    rows: list[dict[str, Any]] = []
    ratings_list = payload.get("ratings") or []
    now = utcnow()

    for entry in ratings_list:
        src_key = str(entry.get("source", "")).lower().strip()
        if src_key not in SOURCE_MAPPING:
            continue

        target_source, _expected_scale = SOURCE_MAPPING[src_key]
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

        rows.append(
            {
                "title_id": title_id,
                "source_code": target_source,
                "provider_code": provider_code,
                "raw_score": raw_val,
                "raw_scale": scale,
                "normalized_score": norm_val,
                "vote_count": int(votes) if votes is not None else None,
                "source_url": sanitize_http_url(url) if isinstance(url, str) else None,
                "fetched_at": now,
            }
        )

    return rows


def _fetch_mdblist_for_title(
    client: httpx.Client,
    api_key: str,
    imdb_id: str,
) -> tuple[dict[str, Any] | None, int | None, bool, str | None]:
    """
    Performs a read-only HTTP call to MDBList (safe to run in worker threads).
    Returns `(payload, status_code, is_transient, err_msg)`.
    """
    try:
        resp = client.get(MDBLIST_API_URL, params={"apikey": api_key, "i": imdb_id})
        if resp.status_code == 429:
            return None, 429, False, None
        if resp.status_code >= 500:
            return (
                None,
                resp.status_code,
                True,
                sanitize_log_text(f"Server error '{resp.status_code}' for url '{resp.url}'"),
            )
        resp.raise_for_status()
        return resp.json(), resp.status_code, False, None
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        return None, None, True, sanitize_log_text(exc)
    except Exception as exc:
        return None, None, False, sanitize_log_text(exc)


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
        title.mdblist_fetched_at = utcnow()
        rows = parse_mdblist_ratings(title.id, payload, provider_code=self.code)
        if rows:
            bulk_upsert_title_ratings(db, rows)
        return len(rows)

    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        api_key = get_settings().mdblist_api_key
        if not api_key:
            raise RuntimeError("MDBLIST_API_KEY não configurada no arquivo .env.")

        daily_limit = int(config.get("daily_limit", 900))
        refresh_after_days = int(config.get("refresh_after_days", 30))

        candidates = self._select_candidates(db, daily_limit, refresh_after_days)
        total = len(candidates)
        log(f"MDBList: selecionados {total} títulos (limite diário configurado: {daily_limit}).")

        result = ExtractionResult()
        if total == 0:
            return result

        chunk_size = 20
        next_log_at = 200
        consecutive_transient = 0
        limits = httpx.Limits(max_connections=8, max_keepalive_connections=4)
        with (
            httpx.Client(
                timeout=15.0,
                limits=limits,
                headers={"User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)"},
            ) as client,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            for start in range(0, total, chunk_size):
                chunk = candidates[start : start + chunk_size]
                futures = [
                    pool.submit(_fetch_mdblist_for_title, client, api_key, t.imdb_id)
                    for t in chunk
                ]

                chunk_rating_rows: list[dict[str, Any]] = []
                stopped = False
                for title, fut in zip(chunk, futures):
                    payload, status_code, is_transient, err_msg = fut.result()
                    if status_code == 429:
                        log("MDBList: cota diária atingida (429), pausando até próxima execução.")
                        result.partial = True
                        stopped = True
                        break
                    if is_transient:
                        log(f"MDBList erro transitório em {title.imdb_id}: {err_msg}")
                        consecutive_transient += 1
                        if consecutive_transient >= 15:
                            log(
                                "MDBList: instabilidade persistente (15 erros transitórios consecutivos), "
                                "encerrando lote parcialmente para nova tentativa."
                            )
                            result.partial = True
                            stopped = True
                            break
                        continue
                    consecutive_transient = 0
                    if err_msg:
                        log(f"MDBList erro em {title.imdb_id}: {err_msg}")
                        title.mdblist_fetched_at = utcnow()
                        result.items_processed += 1
                        continue
                    if payload is None:
                        continue
                    if payload.get("response") is False:
                        err = str(payload.get("error", ""))
                        if "limit" in err.lower():
                            log(f"MDBList: limite atingido ({err}).")
                            result.partial = True
                            stopped = True
                            break
                        title.mdblist_fetched_at = utcnow()
                        result.items_processed += 1
                        continue

                    title.mdblist_fetched_at = utcnow()
                    rows = parse_mdblist_ratings(title.id, payload, provider_code=self.code)
                    if rows:
                        chunk_rating_rows.extend(rows)
                        result.items_updated += 1
                    result.items_processed += 1

                if chunk_rating_rows:
                    bulk_upsert_title_ratings(db, chunk_rating_rows)
                db.commit()

                if stopped:
                    break

                if result.items_processed >= next_log_at and result.items_processed < total:
                    log(
                        f"MDBList progresso: {result.items_processed}/{total} "
                        f"({result.items_updated} atualizados)..."
                    )
                    next_log_at += 200

        log(f"MDBList concluído: {result.items_processed} processados, {result.items_updated} atualizados.")
        return result
