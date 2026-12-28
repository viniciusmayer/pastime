"""Add scheduler_mode column to data_sources (daily_sync vs dedicated)

Revision ID: 0005_source_scheduler_mode
Revises: 0004_non_unique_tmdb_id
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_source_scheduler_mode"
down_revision: Union[str, None] = "0004_non_unique_tmdb_id"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "data_sources",
        sa.Column(
            "scheduler_mode",
            sa.String(length=20),
            nullable=False,
            server_default="daily_sync",
        ),
    )
    op.execute("UPDATE data_sources SET scheduler_mode = 'dedicated' WHERE code = 'omdb'")


def downgrade() -> None:
    op.drop_column("data_sources", "scheduler_mode")
