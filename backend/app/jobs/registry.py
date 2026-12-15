from __future__ import annotations

from app.jobs.base import BaseSourceExtractor
from app.jobs.imdb import ImdbDatasetExtractor
from app.jobs.mdblist import MdbListExtractor
from app.jobs.omdb import OmdbExtractor
from app.jobs.tmdb import TmdbExtractor
from app.jobs.trakt import TraktExtractor

EXTRACTORS: dict[str, BaseSourceExtractor] = {
    "imdb": ImdbDatasetExtractor(),
    "tmdb": TmdbExtractor(),
    "mdblist": MdbListExtractor(),
    "omdb": OmdbExtractor(),
    "trakt": TraktExtractor(),
}


def get_extractor(code: str) -> BaseSourceExtractor:
    extractor = EXTRACTORS.get(code)
    if extractor is None:
        raise ValueError(f"Extrator não registrado para a fonte '{code}'.")
    return extractor
