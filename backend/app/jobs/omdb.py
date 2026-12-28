from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import re
from typing import Any

import httpx
from sqlalchemy import nullsfirst, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.jobs.base import BaseSourceExtractor, ExtractionResult, LogFn, sanitize_log_text, upsert_title_rating
from app.models import Title, utcnow

OMDB_API_URL = "https://www.omdbapi.com/"

_WINS_RE = re.compile(r"(\d+)\s+wins?\b", re.IGNORECASE)
_NOMS_RE = re.compile(r"(\d+)\s+nominations?\b", re.IGNORECASE)
_LEAD_WON_RE = re.compile(r"\bWon\s+(\d+)\b", re.IGNORECASE)
_LEAD_NOM_RE = re.compile(r"\bNominated\s+for\s+(\d+)\b", re.IGNORECASE)
_ANOTHER_RE = re.compile(r"\bAnother\b", re.IGNORECASE)


def parse_omdb_awards(raw: str | None) -> tuple[int, int, str | None]:
    """
    Parses OMDb's free-form 'Awards' string into (total_wins, total_nominations, clean_summary).
    Handles both modern ('Won 7 Oscars. 21 wins & 43 nominations total') and legacy
    ('Won 6 Oscars. Another 50 wins & 28 nominations.') OMDb formats.
    """
    if not raw or not isinstance(raw, str):
        return 0, 0, None
    summary = raw.strip()
    if not summary or summary.upper() == "N/A":
        return 0, 0, None

    wins_match = _WINS_RE.search(summary)
    noms_match = _NOMS_RE.search(summary)
    base_wins = int(wins_match.group(1)) if wins_match else 0
    base_noms = int(noms_match.group(1)) if noms_match else 0

    lead_won = sum(int(m.group(1)) for m in _LEAD_WON_RE.finditer(summary))
    lead_nom = sum(int(m.group(1)) for m in _LEAD_NOM_RE.finditer(summary))

    if _ANOTHER_RE.search(summary):
        total_wins = base_wins + lead_won
        total_noms = base_noms + lead_nom
    else:
        total_wins = max(base_wins, lead_won)
        total_noms = max(base_noms, lead_nom)

    return total_wins, total_noms, summary[:512]


def _fetch_omdb_for_title(
    client: httpx.Client,
    api_key: str,
    imdb_id: str,
) -> tuple[dict[str, Any] | None, int | None, str | None]:
    """Performs read-only HTTP call to OMDb API (safe to run in worker threads)."""
    try:
        resp = client.get(OMDB_API_URL, params={"apikey": api_key, "i": imdb_id})
        if resp.status_code in (401, 429):
            return None, resp.status_code, None
        resp.raise_for_status()
        return resp.json(), resp.status_code, None
    except Exception as exc:
        return None, None, sanitize_log_text(exc)


class OmdbExtractor(BaseSourceExtractor):
    """Fetches Awards/Nominations, Rotten Tomatoes (Tomatometer) and Metacritic (Metascore) via OMDb API."""

    code = "omdb"

    def is_api_key_configured(self) -> bool:
        return bool(get_settings().omdb_api_key)

    def _select_candidates(self, db: Session, daily_limit: int, refresh_after_days: int) -> list[Title]:
        stale_cutoff = utcnow() - timedelta(days=refresh_after_days)
        stmt = (
            select(Title)
            .where(
                or_(
                    Title.omdb_fetched_at.is_(None),
                    Title.omdb_fetched_at < stale_cutoff,
                    Title.awards_wins.is_(None),
                )
            )
            .order_by(nullsfirst(Title.omdb_fetched_at.asc()), Title.imdb_votes.desc().nullslast())
            .limit(daily_limit)
        )
        return list(db.scalars(stmt).all())

    def ingest_payload(self, db: Session, title: Title, payload: dict[str, Any]) -> int:
        title.omdb_fetched_at = utcnow()
        written = 0

        if payload.get("Response") != "True":
            return 0

        # Awards & nominations
        wins, nominations, summary = parse_omdb_awards(payload.get("Awards"))
        title.awards_wins = wins
        title.awards_nominations = nominations
        title.awards_summary = summary
        if wins > 0 or nominations > 0 or summary is not None:
            written += 1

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
        total = len(candidates)
        log(f"OMDb: selecionados {total} títulos.")

        result = ExtractionResult()
        if total == 0:
            return result

        chunk_size = 50
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
        with (
            httpx.Client(
                timeout=20.0,
                limits=limits,
                headers={"User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)"},
            ) as client,
            ThreadPoolExecutor(max_workers=10) as pool,
        ):
            for start in range(0, total, chunk_size):
                chunk = candidates[start : start + chunk_size]
                futures = [
                    pool.submit(_fetch_omdb_for_title, client, api_key, t.imdb_id)
                    for t in chunk
                ]

                stopped_for_limit = False
                for title, fut in zip(chunk, futures):
                    payload, status_code, err_msg = fut.result()
                    if status_code in (401, 429):
                        log(f"OMDb: limite diário ou erro de chave ({status_code}).")
                        result.partial = True
                        stopped_for_limit = True
                        break
                    if err_msg:
                        log(f"OMDb erro em {title.imdb_id}: {err_msg}")
                        title.omdb_fetched_at = utcnow()
                        result.items_processed += 1
                        continue
                    if payload is None:
                        continue
                    if "limit" in str(payload.get("Error", "")).lower():
                        log(f"OMDb: cota diária atingida ({payload.get('Error')}).")
                        result.partial = True
                        stopped_for_limit = True
                        break

                    written = self.ingest_payload(db, title, payload)
                    result.items_processed += 1
                    if written > 0:
                        result.items_updated += 1

                db.commit()
                if stopped_for_limit:
                    break

                if result.items_processed % 500 == 0 and result.items_processed < total:
                    log(
                        f"OMDb progresso: {result.items_processed}/{total} "
                        f"({result.items_updated} atualizados)..."
                    )

        log(f"OMDb concluído: {result.items_processed} processados, {result.items_updated} atualizados.")
        return result
