"""Add user timezone preference and normalize daily_sync cron presets

Revision ID: 0006_user_timezone
Revises: 0005_source_scheduler_mode
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_user_timezone"
down_revision: Union[str, None] = "0005_source_scheduler_mode"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "timezone",
            sa.String(length=64),
            nullable=False,
            server_default="America/Sao_Paulo",
        ),
    )

    # Normalize existing daily_sync sources to canonical UTC cadence presets
    # (1x/day: 0 0 * * *, 1x/week: 0 0 * * 0, every 15 days: 0 0 1,15 * *, 1x/month: 0 0 1 * *)
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, cron_expression FROM data_sources WHERE scheduler_mode = 'daily_sync'")
    ).fetchall()
    for row_id, expr in rows:
        parts = (expr or "").strip().split()
        if len(parts) == 5:
            _min, _hr, dom, _mon, dow = parts
            if dom == "1,15" and dow == "*":
                canonical = "0 0 1,15 * *"
            elif dom == "1" and dow == "*":
                canonical = "0 0 1 * *"
            elif dom == "*" and dow != "*":
                canonical = "0 0 * * 0"
            else:
                canonical = "0 0 * * *"
        else:
            canonical = "0 0 * * *"

        if canonical != expr:
            conn.execute(
                sa.text("UPDATE data_sources SET cron_expression = :expr WHERE id = :id"),
                {"expr": canonical, "id": row_id},
            )


def downgrade() -> None:
    op.drop_column("users", "timezone")
