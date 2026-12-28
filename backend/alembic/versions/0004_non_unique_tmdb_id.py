"""Make titles.tmdb_id index non-unique (TMDb movie IDs and TV IDs share the same integer space)

Revision ID: 0004_non_unique_tmdb_id
Revises: 0003_title_awards
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004_non_unique_tmdb_id"
down_revision: Union[str, None] = "0003_title_awards"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_titles_tmdb_id", table_name="titles")
    op.create_index("ix_titles_tmdb_id", "titles", ["tmdb_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_titles_tmdb_id", table_name="titles")
    op.create_index("ix_titles_tmdb_id", "titles", ["tmdb_id"], unique=True)
