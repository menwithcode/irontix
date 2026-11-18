"""per-set targets: each of the 3 sets of an exercise has its own reps and weight

Revision ID: 0014_set_targets
Revises: 0013_pause_protection
Create Date: 2026-11-16 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0014_set_targets"
down_revision: Union[str, None] = "0013_pause_protection"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gym_set_targets",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("entry_id", sa.Integer(), nullable=False),
        sa.Column("set_number", sa.Integer(), nullable=False),
        sa.Column("target_reps", sa.Integer(), nullable=False),
        sa.Column("target_weight_kg", sa.Numeric(6, 2), nullable=False),
        sa.Column("target_strength", sa.Numeric(8, 3), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("set_number BETWEEN 1 AND 3", name="gst_set_number_known"),
        sa.CheckConstraint("target_reps BETWEEN 8 AND 13", name="gst_reps_range"),
        sa.CheckConstraint("target_weight_kg > 0", name="gst_weight_positive"),
        sa.ForeignKeyConstraint(["entry_id"], ["gym_plan_entries.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("entry_id", "set_number", name="uq_gst_entry_set"),
    )


def downgrade() -> None:
    op.drop_table("gym_set_targets")
