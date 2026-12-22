from __future__ import annotations

import csv
import gzip
import io
import tempfile
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.jobs.base import BaseSourceExtractor, ExtractionResult, LogFn
from app.models import Genre, Title, TitleGenre, TitleRating, utcnow

IMDB_RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"
IMDB_BASICS_URL = "https://datasets.imdbws.com/title.basics.tsv.gz"


def _dialect_insert(db: Session, model: Any):
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        return pg_insert(model)
    if dialect == "sqlite":
        return sqlite_insert(model)
    raise RuntimeError(f"Dialeto SQL não suportado para bulk upsert: {dialect}")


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
        total_bytes = 0
        with client.stream("GET", url, follow_redirects=True, timeout=180.0) as resp:
            resp.raise_for_status()
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                    fh.write(chunk)
                    total_bytes += len(chunk)
        log(f"Download concluído: {dest.name} ({total_bytes / (1024 * 1024):.1f} MB).")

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

        # Step 2: Parse basics and keep matching unique titles
        candidates: list[dict[str, Any]] = []
        seen_tconst: set[str] = set()
        basics_reader = csv.DictReader(basics_stream, delimiter="\t")
        for row in basics_reader:
            tconst = row.get("tconst")
            if not tconst or tconst not in ratings_map or tconst in seen_tconst:
                continue
            title_type = row.get("titleType", "")
            if allowed_types and title_type not in allowed_types:
                continue
            if row.get("isAdult") == "1":
                continue

            seen_tconst.add(tconst)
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

        total_candidates = len(candidates)
        log(f"Processando {total_candidates} títulos do catálogo IMDb em lotes...")

        if total_candidates == 0:
            log("IMDb concluído: 0 títulos elegíveis para processar.")
            return ExtractionResult()

        # Step 3: Upsert all genres in a single batch
        all_genre_names = sorted({g for item in candidates for g in item["genres"]})
        if all_genre_names:
            genre_insert = _dialect_insert(db, Genre).values([{"name": name} for name in all_genre_names])
            db.execute(genre_insert.on_conflict_do_nothing(index_elements=["name"]))
            db.flush()

        genre_name_to_id: dict[str, int] = {
            name: gid for name, gid in db.execute(select(Genre.name, Genre.id)).all()
        }

        # Step 4: Lightweight lookup of existing imdb_ids (no ORM relationship loading)
        existing_imdb_ids: set[str] = set(db.scalars(select(Title.imdb_id)).all())

        dialect = db.get_bind().dialect.name
        chunk_size = 1000 if dialect == "postgresql" else 50
        log_step = 5000 if total_candidates >= 5000 else total_candidates
        next_log_at = log_step

        result = ExtractionResult()

        # Step 5: Bulk upsert titles, ratings and title_genres in chunks
        for start in range(0, total_candidates, chunk_size):
            chunk = candidates[start : start + chunk_size]
            now = utcnow()

            created_in_chunk = sum(1 for item in chunk if item["imdb_id"] not in existing_imdb_ids)
            updated_in_chunk = len(chunk) - created_in_chunk

            title_rows = [
                {
                    "imdb_id": item["imdb_id"],
                    "title_type": item["title_type"],
                    "primary_title": item["primary_title"],
                    "original_title": item["original_title"],
                    "release_year": item["release_year"],
                    "end_year": item["end_year"],
                    "runtime_minutes": item["runtime_minutes"],
                    "imdb_rating": item["imdb_rating"],
                    "imdb_votes": item["imdb_votes"],
                    "streaming_providers": [],
                    "created_at": now,
                    "updated_at": now,
                }
                for item in chunk
            ]

            t_ins = _dialect_insert(db, Title).values(title_rows)
            t_upsert = t_ins.on_conflict_do_update(
                index_elements=["imdb_id"],
                set_={
                    "title_type": t_ins.excluded.title_type,
                    "primary_title": t_ins.excluded.primary_title,
                    "original_title": t_ins.excluded.original_title,
                    "release_year": t_ins.excluded.release_year,
                    "end_year": t_ins.excluded.end_year,
                    "runtime_minutes": t_ins.excluded.runtime_minutes,
                    "imdb_rating": t_ins.excluded.imdb_rating,
                    "imdb_votes": t_ins.excluded.imdb_votes,
                    "updated_at": t_ins.excluded.updated_at,
                },
            ).returning(Title.id, Title.imdb_id)

            returned_rows = db.execute(t_upsert).all()
            imdb_to_id = {imdb_id: tid for tid, imdb_id in returned_rows}

            rating_rows = []
            genre_pairs: set[tuple[int, int]] = set()
            for item in chunk:
                imdb_id = item["imdb_id"]
                tid = imdb_to_id.get(imdb_id)
                if tid is None:
                    continue

                raw_score = float(item["imdb_rating"])
                clamped = round(max(0.0, min(10.0, raw_score)), 2)
                rating_rows.append(
                    {
                        "title_id": tid,
                        "source_code": "imdb_rating",
                        "provider_code": self.code,
                        "raw_score": raw_score,
                        "raw_scale": "10",
                        "normalized_score": clamped,
                        "vote_count": item["imdb_votes"],
                        "source_url": f"https://www.imdb.com/title/{imdb_id}/",
                        "fetched_at": now,
                    }
                )

                for g_name in item["genres"]:
                    gid = genre_name_to_id.get(g_name)
                    if gid is not None:
                        genre_pairs.add((tid, gid))

            if rating_rows:
                r_ins = _dialect_insert(db, TitleRating).values(rating_rows)
                r_upsert = r_ins.on_conflict_do_update(
                    index_elements=["title_id", "source_code"],
                    set_={
                        "provider_code": r_ins.excluded.provider_code,
                        "raw_score": r_ins.excluded.raw_score,
                        "raw_scale": r_ins.excluded.raw_scale,
                        "normalized_score": r_ins.excluded.normalized_score,
                        "vote_count": r_ins.excluded.vote_count,
                        "source_url": r_ins.excluded.source_url,
                        "fetched_at": r_ins.excluded.fetched_at,
                    },
                )
                db.execute(r_upsert)

            if genre_pairs:
                genre_rows = [{"title_id": tid, "genre_id": gid} for tid, gid in genre_pairs]
                tg_ins = _dialect_insert(db, TitleGenre).values(genre_rows)
                db.execute(tg_ins.on_conflict_do_nothing(index_elements=["title_id", "genre_id"]))

            db.commit()

            existing_imdb_ids.update(imdb_to_id.keys())
            result.items_created += created_in_chunk
            result.items_updated += updated_in_chunk
            result.items_processed += len(chunk)

            if result.items_processed >= next_log_at and result.items_processed < total_candidates:
                log(
                    f"Progresso IMDb: {result.items_processed}/{total_candidates} títulos "
                    f"(+{result.items_created} criados, ~{result.items_updated} atualizados)..."
                )
                next_log_at += log_step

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
