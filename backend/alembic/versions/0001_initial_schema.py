"""Initial schema for IMDBSurfer v2

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("google_sub", sa.String(length=255), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("avatar_url", sa.String(length=512), nullable=True),
        sa.Column("role", sa.String(length=20), nullable=False, server_default="user"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)

    op.create_table(
        "genres",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=80), nullable=False),
    )
    op.create_index("ix_genres_name", "genres", ["name"], unique=True)

    op.create_table(
        "people",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("imdb_nconst", sa.String(length=32), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
    )
    op.create_index("ix_people_imdb_nconst", "people", ["imdb_nconst"], unique=True)
    op.create_index("ix_people_name", "people", ["name"], unique=False)

    op.create_table(
        "titles",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("imdb_id", sa.String(length=32), nullable=False),
        sa.Column("tmdb_id", sa.Integer(), nullable=True),
        sa.Column("title_type", sa.String(length=32), nullable=False, server_default="movie"),
        sa.Column("primary_title", sa.String(length=512), nullable=False),
        sa.Column("original_title", sa.String(length=512), nullable=True),
        sa.Column("pt_br_title", sa.String(length=512), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("end_year", sa.Integer(), nullable=True),
        sa.Column("runtime_minutes", sa.Integer(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=True),
        sa.Column("poster_url", sa.String(length=512), nullable=True),
        sa.Column("backdrop_url", sa.String(length=512), nullable=True),
        sa.Column("streaming_providers", sa.JSON(), nullable=False),
        sa.Column("imdb_votes", sa.Integer(), nullable=True),
        sa.Column("imdb_rating", sa.Float(), nullable=True),
        sa.Column("tmdb_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mdblist_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("omdb_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trakt_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_titles_imdb_id", "titles", ["imdb_id"], unique=True)
    op.create_index("ix_titles_tmdb_id", "titles", ["tmdb_id"], unique=True)
    op.create_index("ix_titles_title_type", "titles", ["title_type"], unique=False)
    op.create_index("ix_titles_primary_title", "titles", ["primary_title"], unique=False)
    op.create_index("ix_titles_release_year", "titles", ["release_year"], unique=False)
    op.create_index("ix_titles_imdb_votes", "titles", ["imdb_votes"], unique=False)

    op.create_table(
        "title_genres",
        sa.Column("title_id", sa.Integer(), sa.ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("genre_id", sa.Integer(), sa.ForeignKey("genres.id", ondelete="CASCADE"), primary_key=True),
    )

    op.create_table(
        "title_people",
        sa.Column("title_id", sa.Integer(), sa.ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("person_id", sa.Integer(), sa.ForeignKey("people.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role", sa.String(length=32), primary_key=True),
    )

    op.create_table(
        "data_sources",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("provides_ratings", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cron_expression", sa.String(length=64), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=32), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_data_sources_code", "data_sources", ["code"], unique=True)

    op.create_table(
        "title_ratings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("title_id", sa.Integer(), sa.ForeignKey("titles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_code", sa.String(length=50), nullable=False),
        sa.Column("provider_code", sa.String(length=50), nullable=False),
        sa.Column("raw_score", sa.Float(), nullable=False),
        sa.Column("raw_scale", sa.String(length=20), nullable=False),
        sa.Column("normalized_score", sa.Float(), nullable=False),
        sa.Column("vote_count", sa.Integer(), nullable=True),
        sa.Column("source_url", sa.String(length=512), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("title_id", "source_code", name="uq_title_rating_source"),
    )
    op.create_index("ix_title_ratings_title_id", "title_ratings", ["title_id"], unique=False)
    op.create_index("ix_title_ratings_source_code", "title_ratings", ["source_code"], unique=False)
    op.create_index("ix_title_ratings_source_score", "title_ratings", ["source_code", "normalized_score"], unique=False)

    op.create_table(
        "user_ranking_config",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("preset_name", sa.String(length=64), nullable=False, server_default="balanced"),
        sa.Column("weights_json", sa.JSON(), nullable=False),
        sa.Column("min_votes_filter", sa.Integer(), nullable=False, server_default="1000"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "user_title_ranking",
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("title_id", sa.Integer(), sa.ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("previous_score", sa.Float(), nullable=True),
        sa.Column("score_delta", sa.Float(), nullable=True),
        sa.Column("sources_matched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("breakdown_json", sa.JSON(), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_title_ranking_user_score", "user_title_ranking", ["user_id", "score"], unique=False)

    op.create_table(
        "user_title_state",
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("title_id", sa.Integer(), sa.ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("watched", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("watchlist", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ignored", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("personal_rating", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("watched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_user_title_state_user_flags",
        "user_title_state",
        ["user_id", "watched", "watchlist", "ignored"],
        unique=False,
    )

    op.create_table(
        "job_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trigger_type", sa.String(length=20), nullable=False, server_default="cron"),
        sa.Column("triggered_by_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
        sa.Column("items_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("log_output", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_job_runs_source_created", "job_runs", ["source_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_table("job_runs")
    op.drop_table("user_title_state")
    op.drop_table("user_title_ranking")
    op.drop_table("user_ranking_config")
    op.drop_table("title_ratings")
    op.drop_table("data_sources")
    op.drop_table("title_people")
    op.drop_table("title_genres")
    op.drop_table("titles")
    op.drop_table("people")
    op.drop_table("genres")
    op.drop_table("users")
