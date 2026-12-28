"""Add awards_summary, awards_wins and awards_nominations to titles

Revision ID: 0003_title_awards
Revises: 0002_user_streaming_providers
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_title_awards"
down_revision: Union[str, None] = "0002_user_streaming_providers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("titles", sa.Column("awards_summary", sa.String(length=512), nullable=True))
    op.add_column("titles", sa.Column("awards_wins", sa.Integer(), nullable=True))
    op.add_column("titles", sa.Column("awards_nominations", sa.Integer(), nullable=True))
    op.create_index("ix_titles_awards_wins", "titles", ["awards_wins"], unique=False)
    op.create_index("ix_titles_awards_nominations", "titles", ["awards_nominations"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_titles_awards_nominations", table_name="titles")
    op.drop_index("ix_titles_awards_wins", table_name="titles")
    op.drop_column("titles", "awards_nominations")
    op.drop_column("titles", "awards_wins")
    op.drop_column("titles", "awards_summary")
