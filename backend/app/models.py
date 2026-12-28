from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="user")  # "admin" | "user"
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="America/Sao_Paulo")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    ranking_config: Mapped[UserRankingConfig | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    title_states: Mapped[list[UserTitleState]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    title_rankings: Mapped[list[UserTitleRanking]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Genre(Base):
    __tablename__ = "genres"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)


class TitleGenre(Base):
    __tablename__ = "title_genres"

    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True)
    genre_id: Mapped[int] = mapped_column(ForeignKey("genres.id", ondelete="CASCADE"), primary_key=True)


class Person(Base):
    __tablename__ = "people"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    imdb_nconst: Mapped[str | None] = mapped_column(String(32), unique=True, index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(255), index=True, nullable=False)


class TitlePerson(Base):
    __tablename__ = "title_people"

    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), primary_key=True)  # "director" | "actor" | "writer"


class Title(Base):
    __tablename__ = "titles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    imdb_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    title_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False, default="movie")
    primary_title: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    original_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    pt_br_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    release_year: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    end_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    poster_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    backdrop_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    streaming_providers: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)

    imdb_votes: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    imdb_rating: Mapped[float | None] = mapped_column(Float, nullable=True)

    awards_summary: Mapped[str | None] = mapped_column(String(512), nullable=True)
    awards_wins: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    awards_nominations: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)

    tmdb_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mdblist_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    omdb_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trakt_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    genres: Mapped[list[Genre]] = relationship(secondary="title_genres", lazy="selectin")
    ratings: Mapped[list[TitleRating]] = relationship(
        back_populates="title", cascade="all, delete-orphan", lazy="selectin"
    )
    people_links: Mapped[list[TitlePerson]] = relationship(cascade="all, delete-orphan")


class DataSource(Base):
    """Represents a configurable data extraction source / cronjob managed by admins."""

    __tablename__ = "data_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    provides_ratings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scheduler_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="daily_sync")  # "daily_sync" | "dedicated"
    cron_expression: Mapped[str] = mapped_column(String(64), nullable=False, default="0 3 * * *")
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    runs: Mapped[list[JobRun]] = relationship(
        back_populates="source", cascade="all, delete-orphan", order_by="desc(JobRun.created_at)"
    )


class TitleRating(Base):
    """Stores a title's rating from a specific rating source (imdb, rt_critics, rt_audience, metacritic, letterboxd, tmdb, trakt)."""

    __tablename__ = "title_ratings"
    __table_args__ = (
        UniqueConstraint("title_id", "source_code", name="uq_title_rating_source"),
        Index("ix_title_ratings_source_score", "source_code", "normalized_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"), index=True, nullable=False)
    source_code: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    provider_code: Mapped[str] = mapped_column(String(50), nullable=False)
    raw_score: Mapped[float] = mapped_column(Float, nullable=False)
    raw_scale: Mapped[str] = mapped_column(String(20), nullable=False, default="10")  # "10" | "100" | "5"
    normalized_score: Mapped[float] = mapped_column(Float, nullable=False)  # 0.00 to 10.00
    vote_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    title: Mapped[Title] = relationship(back_populates="ratings")


class UserRankingConfig(Base):
    __tablename__ = "user_ranking_config"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    preset_name: Mapped[str] = mapped_column(String(64), nullable=False, default="balanced")
    weights_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    min_votes_filter: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    streaming_providers_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="ranking_config")


class UserTitleRanking(Base):
    __tablename__ = "user_title_ranking"
    __table_args__ = (
        Index("ix_user_title_ranking_user_score", "user_id", "score"),
    )

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    previous_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    sources_matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    breakdown_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    user: Mapped[User] = relationship(back_populates="title_rankings")
    title: Mapped[Title] = relationship()


class UserTitleState(Base):
    __tablename__ = "user_title_state"
    __table_args__ = (
        Index("ix_user_title_state_user_flags", "user_id", "watched", "watchlist", "ignored"),
    )

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True)
    watched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    watchlist: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ignored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    personal_rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    watched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="title_states")
    title: Mapped[Title] = relationship()


class JobRun(Base):
    __tablename__ = "job_runs"
    __table_args__ = (
        Index("ix_job_runs_source_created", "source_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False, default="cron")  # "cron" | "manual"
    triggered_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    items_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    log_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    source: Mapped[DataSource] = relationship(back_populates="runs")
