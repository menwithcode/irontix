"""server metrics

Revision ID: 0009_server_metrics
Revises: 0008_admin_audit
Create Date: 2026-11-10 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_server_metrics"
down_revision: Union[str, None] = "0008_admin_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "server_metrics",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("cpus", sa.Integer(), nullable=False),
        sa.Column("cpu_pct", sa.Float(), nullable=False),
        sa.Column("mem_pct", sa.Float(), nullable=False),
        sa.Column("mem_used_mb", sa.Integer(), nullable=False),
        sa.Column("swap_pct", sa.Float(), nullable=False),
        sa.Column("disk_pct", sa.Float(), nullable=False),
        sa.Column("load1", sa.Float(), nullable=False),
        sa.Column("load5", sa.Float(), nullable=False),
        sa.Column("db_conns", sa.Integer(), nullable=True),
        sa.Column("db_max", sa.Integer(), nullable=True),
        sa.Column("redis_mb", sa.Float(), nullable=True),
        sa.Column("req_count", sa.Integer(), nullable=False),
        sa.Column("req_4xx", sa.Integer(), nullable=False),
        sa.Column("req_5xx", sa.Integer(), nullable=False),
        sa.Column("avg_ms", sa.Float(), nullable=True),
        sa.Column("p95_ms", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_server_metrics_ts", "server_metrics", ["ts"])


def downgrade() -> None:
    op.drop_index("ix_server_metrics_ts", table_name="server_metrics")
    op.drop_table("server_metrics")
