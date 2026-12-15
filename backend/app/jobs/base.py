from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import TitleRating, utcnow

LogFn = Callable[[str], None]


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
            source_url=source_url,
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
    if source_url:
        existing.source_url = source_url
    existing.fetched_at = utcnow()
    return False


class BaseSourceExtractor(ABC):
    code: str

    def is_api_key_configured(self) -> bool:
        return True

    @abstractmethod
    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        raise NotImplementedError
