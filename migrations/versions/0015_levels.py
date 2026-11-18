"""per-exercise levels and the level-up / add-more choices

Revision ID: 0015_levels
Revises: 0014_set_targets
Create Date: 2026-11-16 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0015_levels"
down_revision: Union[str, None] = "0014_set_targets"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gym_exercise_levels",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("exercise_id", sa.String(length=8), nullable=False),
        sa.Column("level_idx", sa.Integer(), nullable=False),
        sa.Column("weeks_below", sa.Integer(), server_default="0", nullable=False),
        sa.Column("up_action", sa.String(length=8), nullable=True),
        sa.Column("replaced_from_exercise_id", sa.String(length=8), nullable=True),
        sa.Column("replaced_targets", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("level_idx BETWEEN 0 AND 3", name="gel_level_known"),
        sa.CheckConstraint("up_action IS NULL OR up_action IN ('kept','replaced')", name="gel_action_known"),
        sa.ForeignKeyConstraint(["exercise_id"], ["gym_exercises.exercise_id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "exercise_id", name="uq_gel_user_exercise"),
    )
    op.create_table(
        "gym_level_prompts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("exercise_id", sa.String(length=8), nullable=True),
        sa.Column("day_category", sa.String(length=8), nullable=True),
        sa.Column("from_level", sa.Integer(), nullable=False),
        sa.Column("to_level", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("choice", sa.String(length=10), nullable=True),
        sa.Column("chosen_exercise_id", sa.String(length=8), nullable=True),
        sa.CheckConstraint("kind IN ('level_up','add_more')", name="glp_kind_known"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_glp_user_open", "gym_level_prompts", ["user_id", "resolved_at"])
    op.create_index("uq_glp_one_open_level_up", "gym_level_prompts", ["user_id", "exercise_id"], unique=True,
                    postgresql_where=sa.text("kind = 'level_up' AND resolved_at IS NULL"))


def downgrade() -> None:
    op.drop_index("uq_glp_one_open_level_up", table_name="gym_level_prompts")
    op.drop_index("ix_glp_user_open", table_name="gym_level_prompts")
    op.drop_table("gym_level_prompts")
    op.drop_table("gym_exercise_levels")
