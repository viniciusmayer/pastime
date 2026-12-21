from __future__ import annotations

import csv
import gzip
import io
import tempfile
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobs.base import BaseSourceExtractor, ExtractionResult, LogFn, upsert_title_rating
from app.models import Genre, Title, TitleGenre, utcnow

IMDB_RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"
IMDB_BASICS_URL = "https://datasets.imdbws.com/title.basics.tsv.gz"


def _parse_int(val: str | None) -> int | None:
    if not val or val == "\\N":
        return None
    try:
        return int(val)
    except ValueError:
        return None


def _parse_float(val: str | None) -> float | None:
    if not val or val == "\\N":
        return None
    try:
        return float(val)
    except ValueError:
        return None


class ImdbDatasetExtractor(BaseSourceExtractor):
    """Ingests IMDb official daily non-commercial TSV datasets (title.ratings + title.basics)."""

    code = "imdb"

    def _download_to_file(self, client: httpx.Client, url: str, dest: Path, log: LogFn) -> None:
        log(f"Baixando {url}...")
        with client.stream("GET", url, follow_redirects=True, timeout=180.0) as resp:
            resp.raise_for_status()
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                    fh.write(chunk)

    def ingest_streams(
        self,
        db: Session,
        ratings_stream: io.TextIOBase,
        basics_stream: io.TextIOBase,
        config: dict[str, Any],
        log: LogFn,
    ) -> ExtractionResult:
        min_votes = int(config.get("min_votes", 5000))
        allowed_types = set(config.get("title_types", ["movie", "tvSeries", "tvMiniSeries", "tvMovie"]))
        max_titles = int(config.get("max_titles", 30000))

        # Step 1: Parse ratings and keep only titles meeting min_votes
        ratings_map: dict[str, tuple[float, int]] = {}
        reader = csv.DictReader(ratings_stream, delimiter="\t")
        for row in reader:
            votes = _parse_int(row.get("numVotes"))
            rating = _parse_float(row.get("averageRating"))
            tconst = row.get("tconst")
            if tconst and votes is not None and rating is not None and votes >= min_votes:
                ratings_map[tconst] = (rating, votes)

        log(f"IMDb ratings filtrados (votos >= {min_votes}): {len(ratings_map)} títulos elegíveis.")

        # Step 2: Parse basics and keep matching titles
        candidates: list[dict[str, Any]] = []
        basics_reader = csv.DictReader(basics_stream, delimiter="\t")
        for row in basics_reader:
            tconst = row.get("tconst")
            if not tconst or tconst not in ratings_map:
                continue
            title_type = row.get("titleType", "")
            if allowed_types and title_type not in allowed_types:
                continue
            if row.get("isAdult") == "1":
                continue

            avg_rating, num_votes = ratings_map[tconst]
            raw_genres = row.get("genres") or ""
            genres = list(
                dict.fromkeys(g.strip() for g in raw_genres.split(",") if g.strip() and g.strip() != "\\N")
            )

            candidates.append(
                {
                    "imdb_id": tconst,
                    "title_type": title_type,
                    "primary_title": row.get("primaryTitle") or tconst,
                    "original_title": row.get("originalTitle") if row.get("originalTitle") != "\\N" else None,
                    "release_year": _parse_int(row.get("startYear")),
                    "end_year": _parse_int(row.get("endYear")),
                    "runtime_minutes": _parse_int(row.get("runtimeMinutes")),
                    "genres": genres,
                    "imdb_rating": avg_rating,
                    "imdb_votes": num_votes,
                }
            )

        # Sort by votes desc and cap to max_titles so DB stays curated & snappy
        candidates.sort(key=lambda c: c["imdb_votes"], reverse=True)
        if max_titles > 0:
            candidates = candidates[:max_titles]

        log(f"Processando {len(candidates)} títulos do catálogo IMDb...")

        # Cache existing genres
        genre_cache: dict[str, Genre] = {
            g.name: g for g in db.scalars(select(Genre)).all()
        }

        def get_or_create_genre(name: str) -> Genre:
            if name not in genre_cache:
                g = Genre(name=name)
                db.add(g)
                db.flush()
                genre_cache[name] = g
            return genre_cache[name]

        # Cache existing titles by imdb_id
        existing_titles: dict[str, Title] = {
            t.imdb_id: t for t in db.scalars(select(Title)).all()
        }

        result = ExtractionResult()
        batch_counter = 0

        for item in candidates:
            imdb_id = item["imdb_id"]
            title = existing_titles.get(imdb_id)
            if title is None:
                title = Title(
                    imdb_id=imdb_id,
                    title_type=item["title_type"],
                    primary_title=item["primary_title"],
                    original_title=item["original_title"],
                    release_year=item["release_year"],
                    end_year=item["end_year"],
                    runtime_minutes=item["runtime_minutes"],
                    imdb_rating=item["imdb_rating"],
                    imdb_votes=item["imdb_votes"],
                    streaming_providers=[],
                )
                db.add(title)
                db.flush()
                existing_titles[imdb_id] = title
                result.items_created += 1

                for g_name in item["genres"]:
                    g = get_or_create_genre(g_name)
                    db.add(TitleGenre(title_id=title.id, genre_id=g.id))
            else:
                title.title_type = item["title_type"]
                title.primary_title = item["primary_title"]
                title.original_title = item["original_title"]
                title.release_year = item["release_year"]
                title.end_year = item["end_year"]
                title.runtime_minutes = item["runtime_minutes"]
                title.imdb_rating = item["imdb_rating"]
                title.imdb_votes = item["imdb_votes"]
                title.updated_at = utcnow()
                result.items_updated += 1

                if item["genres"] and not title.genres:
                    for g_name in item["genres"]:
                        g = get_or_create_genre(g_name)
                        db.add(TitleGenre(title_id=title.id, genre_id=g.id))

            upsert_title_rating(
                db,
                title_id=title.id,
                source_code="imdb_rating",
                provider_code=self.code,
                raw_score=item["imdb_rating"],
                raw_scale="10",
                normalized_score=item["imdb_rating"],
                vote_count=item["imdb_votes"],
                source_url=f"https://www.imdb.com/title/{imdb_id}/",
            )

            result.items_processed += 1
            batch_counter += 1
            if batch_counter % 500 == 0:
                db.commit()

        db.commit()
        log(
            f"IMDb concluído: {result.items_processed} processados "
            f"({result.items_created} criados, {result.items_updated} atualizados)."
        )
        return result

    def run(self, db: Session, config: dict[str, Any], log: LogFn) -> ExtractionResult:
        with tempfile.TemporaryDirectory(prefix="imdb_datasets_") as tmpdir:
            tmp_path = Path(tmpdir)
            ratings_gz = tmp_path / "title.ratings.tsv.gz"
            basics_gz = tmp_path / "title.basics.tsv.gz"

            with httpx.Client(headers={"User-Agent": "pastime/2.0 (+https://pastime.eleonorvinicius.com)"}) as client:
                self._download_to_file(client, IMDB_RATINGS_URL, ratings_gz, log)
                self._download_to_file(client, IMDB_BASICS_URL, basics_gz, log)

            with (
                gzip.open(ratings_gz, "rt", encoding="utf-8", newline="") as ratings_f,
                gzip.open(basics_gz, "rt", encoding="utf-8", newline="") as basics_f,
            ):
                return self.ingest_streams(db, ratings_f, basics_f, config, log)
