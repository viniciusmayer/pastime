from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import TitleRating, utcnow

LogFn = Callable[[str], None]

_SENSITIVE_QUERY_RE = re.compile(
    r"(?i)([?&](?:api_key|apikey|key|token|access_token|client_secret)=)([^&\s'\"\)<>]+)"
)


def sanitize_log_text(text: str | Exception) -> str:
    """Redacts sensitive API keys/tokens from URLs inside error messages and tracebacks."""
    return _SENSITIVE_QUERY_RE.sub(r"\1***REDACTED***", str(text))


def sanitize_http_url(url: str | None) -> str | None:
    """Validates and normalizes external HTTP(S) URLs, rejecting javascript:/data:/malformed schemes."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        return None
    return cleaned


@dataclass
class ExtractionResult:
    items_processed: int = 0
    items_created: int = 0
    items_updated: int = 0
    partial: bool = False
    logs: list[str] = field(default_factory=list)


def upsert_title_rating(
    db: Session,
    *,
    title_id: int,
    source_code: str,
    provider_code: str,
    raw_score: float,
    raw_scale: str,
    normalized_score: float,
    vote_count: int | None = None,
    source_url: str | None = None,
) -> bool:
    """Insert or update a title's rating for a given source_code. Returns True if created, False if updated."""
    clamped = round(max(0.0, min(10.0, float(normalized_score))), 2)
    safe_url = sanitize_http_url(source_url)
    existing = db.scalar(
        select(TitleRating).where(
            TitleRating.title_id == title_id,
            TitleRating.source_code == source_code,
        )
    )
    if existing is None:
        rating = TitleRating(
            title_id=title_id,
            source_code=source_code,
            provider_code=provider_code,
            raw_score=float(raw_score),
            raw_scale=raw_scale,
            normalized_score=clamped,
            vote_count=vote_count,
            source_url=safe_url,
            fetched_at=utcnow(),
        )
        db.add(rating)
        db.flush()
        return True

    existing.provider_code = provider_code
    existing.raw_score = float(raw_score)
    existing.raw_scale = raw_scale
    existing.normalized_score = clamped
    if vote_count is not None:
        existing.vote_count = vote_count
    if safe_url:
        existing.source_url = safe_url
    existing.fetched_at = utcnow()
    return False


def bulk_upsert_title_ratings(db: Session, rows: list[dict[str, Any]]) -> int:
    """
    Bulk inserts or updates `title_ratings` rows using dialect-specific `ON CONFLICT DO UPDATE`.
    Deduplicates by `(title_id, source_code)` (last wins) to avoid PostgreSQL CardinalityViolation.
    Preserves existing `vote_count` and `source_url` when incoming values are NULL.
    """
    if not rows:
        return 0

    now = utcnow()
    deduped: dict[tuple[int, str], dict[str, Any]] = {}
    for row in rows:
        title_id = int(row["title_id"])
        source_code = str(row["source_code"])
        clamped = round(max(0.0, min(10.0, float(row["normalized_score"]))), 2)
        safe_url = sanitize_http_url(row.get("source_url"))
        deduped[(title_id, source_code)] = {
            "title_id": title_id,
            "source_code": source_code,
            "provider_code": str(row["provider_code"]),
            "raw_score": float(row["raw_score"]),
            "raw_scale": str(row["raw_scale"]),
            "normalized_score": clamped,
            "vote_count": int(row["vote_count"]) if row.get("vote_count") is not None else None,
            "source_url": safe_url,
            "fetched_at": row.get("fetched_at") or now,
        }

    prepared = list(deduped.values())
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        insert_fn = pg_insert
        chunk_size = 500
    elif dialect == "sqlite":
        insert_fn = sqlite_insert
        chunk_size = 50
    else:
        raise RuntimeError(f"Dialeto SQL não suportado para bulk upsert: {dialect}")

    for idx in range(0, len(prepared), chunk_size):
        chunk = prepared[idx : idx + chunk_size]
        ins = insert_fn(TitleRating).values(chunk)
        stmt = ins.on_conflict_do_update(
            index_elements=["title_id", "source_code"],
            set_={
                "provider_code": ins.excluded.provider_code,
                "raw_score": ins.excluded.raw_score,
                "raw_scale": ins.excluded.raw_scale,
                "normalized_score": ins.excluded.normalized_score,
                "vote_count": func.coalesce(ins.excluded.vote_count, TitleRating.vote_count),
                "source_url": func.coalesce(ins.excluded.source_url, TitleRating.source_url),
                "fetched_at": ins.excluded.fetched_at,
            },
        )
        db.execute(stmt)

    return len(prepared)


class BaseSourceExtractor(ABC):
    code: str

    def is_api_key_configured(self) -> bool:
        return True

    @abstractmethod
    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        raise NotImplementedError
