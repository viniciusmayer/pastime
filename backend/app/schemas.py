from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# ==========================================
# Auth & User Schemas
# ==========================================

class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str | None = None
    avatar_url: str | None = None
    role: str
    timezone: str = "America/Sao_Paulo"
    is_active: bool
    created_at: datetime


class UserProfileUpdateIn(BaseModel):
    timezone: str = Field(..., min_length=2, max_length=64)


class AuthStatusOut(BaseModel):
    authenticated: bool
    user: UserOut | None = None
    google_oauth_enabled: bool
    dev_auth_bypass: bool


class DevLoginIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    name: str | None = None


class UserRoleUpdateIn(BaseModel):
    role: Literal["admin", "user"]


# ==========================================
# Ranking Config Schemas
# ==========================================

RelevanceLevel = Literal["off", "low", "medium", "high"]
Direction = Literal["desc", "asc"]


class AttributeWeightConfig(BaseModel):
    level: RelevanceLevel = "medium"
    direction: Direction | None = None  # used by release_year, votes, runtime_minutes


class RankingWeights(BaseModel):
    imdb_rating: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="high"))
    rt_critics: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="medium"))
    rt_audience: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="medium"))
    metacritic: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="medium"))
    letterboxd: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="medium"))
    tmdb_rating: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="low"))
    trakt_rating: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="low"))
    votes: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="medium", direction="desc"))
    awards: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="medium", direction="desc"))
    release_year: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="low", direction="asc"))
    runtime_minutes: AttributeWeightConfig = Field(default_factory=lambda: AttributeWeightConfig(level="low", direction="asc"))


class RankingConfigOut(BaseModel):
    preset_name: str
    weights: RankingWeights
    min_votes_filter: int
    streaming_providers: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class RankingConfigUpdateIn(BaseModel):
    preset_name: str = "custom"
    weights: RankingWeights
    min_votes_filter: int = Field(default=1000, ge=0, le=5_000_000)
    streaming_providers: list[str] | None = None


class UserStreamingProvidersUpdateIn(BaseModel):
    streaming_providers: list[str] = Field(default_factory=list)


class RecalculateResultOut(BaseModel):
    titles_ranked: int
    duration_ms: int
    config: RankingConfigOut


# ==========================================
# Catalog & Titles Schemas
# ==========================================

class TitleRatingOut(BaseModel):
    source_code: str
    provider_code: str
    raw_score: float
    raw_scale: str
    normalized_score: float
    vote_count: int | None = None
    source_url: str | None = None
    fetched_at: datetime


class UserTitleStateOut(BaseModel):
    watched: bool = False
    watchlist: bool = False
    ignored: bool = False
    personal_rating: float | None = None
    notes: str | None = None
    watched_at: datetime | None = None


class UserTitleStateUpdateIn(BaseModel):
    watched: bool | None = None
    watchlist: bool | None = None
    ignored: bool | None = None
    personal_rating: float | None = Field(default=None, ge=0.0, le=10.0)
    notes: str | None = Field(default=None, max_length=2000)


class TitleListItemOut(BaseModel):
    id: int
    imdb_id: str
    tmdb_id: int | None = None
    title_type: str
    primary_title: str
    original_title: str | None = None
    pt_br_title: str | None = None
    release_year: int | None = None
    end_year: int | None = None
    runtime_minutes: int | None = None
    overview: str | None = None
    poster_url: str | None = None
    streaming_providers: list[dict[str, Any]] = Field(default_factory=list)
    imdb_votes: int | None = None
    awards_summary: str | None = None
    awards_wins: int | None = None
    awards_nominations: int | None = None
    genres: list[str] = Field(default_factory=list)
    ratings: list[TitleRatingOut] = Field(default_factory=list)
    user_score: float | None = None
    score_delta: float | None = None
    sources_matched: int = 0
    breakdown: dict[str, Any] = Field(default_factory=dict)
    user_state: UserTitleStateOut = Field(default_factory=UserTitleStateOut)


class TitleListResponse(BaseModel):
    items: list[TitleListItemOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class StreamingProviderStatOut(BaseModel):
    name: str
    logo_url: str | None = None
    count: int = 0


class CatalogStatsOut(BaseModel):
    total_titles: int
    watched_count: int
    watchlist_count: int
    ignored_count: int
    genres: list[str]
    title_types: list[str]
    streaming_providers: list[StreamingProviderStatOut] = Field(default_factory=list)
    user_streaming_providers: list[str] = Field(default_factory=list)


# ==========================================
# Admin Jobs & Data Sources Schemas
# ==========================================

class JobRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int
    source_code: str | None = None
    source_name: str | None = None
    trigger_type: str
    status: str
    items_processed: int
    items_created: int
    items_updated: int
    log_output: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class CloudSchedulerJobOut(BaseModel):
    job_id: str
    schedule: str
    time_zone: str
    state: str
    uri: str
    attempt_deadline: str | None = None
    last_attempt_time: str | None = None
    schedule_time: str | None = None
    last_status_code: int | None = None
    last_status_ok: bool | None = None
    last_status_message: str | None = None


class SchedulerOverviewOut(BaseModel):
    configured: bool
    project_id: str | None = None
    region: str | None = None
    free_tier_limit: int = 3
    total_jobs: int = 0
    daily_sync_job: CloudSchedulerJobOut | None = None
    dedicated_jobs: dict[str, CloudSchedulerJobOut] = Field(default_factory=dict)
    alert_email: str = ""
    error: str | None = None


class DailySyncUpdateIn(BaseModel):
    schedule: str
    time_zone: str = "UTC"
    enabled: bool = True


class DailySyncTriggerOut(BaseModel):
    mode: Literal["gcp", "local"] = "gcp"
    job: CloudSchedulerJobOut | None = None
    executed: list[dict[str, Any]] = Field(default_factory=list)
    skipped: list[dict[str, Any]] = Field(default_factory=list)
    message: str = ""


class DataSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str
    provides_ratings: list[str]
    enabled: bool
    scheduler_mode: Literal["daily_sync", "dedicated"] = "daily_sync"
    cron_expression: str
    config_json: dict[str, Any]
    api_key_configured: bool = True
    last_run_at: datetime | None = None
    last_status: str | None = None
    next_run_at: datetime | None = None
    recent_runs: list[JobRunOut] = Field(default_factory=list)


class DataSourceUpdateIn(BaseModel):
    enabled: bool | None = None
    scheduler_mode: Literal["daily_sync", "dedicated"] | None = None
    cron_expression: str | None = None
    config_json: dict[str, Any] | None = None
