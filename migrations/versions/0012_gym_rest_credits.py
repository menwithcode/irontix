"""rest-day credits

Revision ID: 0012_gym_rest_credits
Revises: 0011_gps_source
Create Date: 2026-11-16 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0012_gym_rest_credits"
down_revision: Union[str, None] = "0011_gps_source"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gym_rest_credits",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("earned_on", sa.Date(), nullable=False),
        sa.Column("earned_by", sa.String(length=8), nullable=False),
        sa.Column("used_for", sa.Date(), nullable=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("earned_by IN ('lift','run','cycle')", name="grc_earned_by_known"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "earned_on", name="uq_grc_user_earned"),
    )
    op.create_index("uq_grc_user_used", "gym_rest_credits", ["user_id", "used_for"], unique=True,
                    postgresql_where=sa.text("used_for IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_grc_user_used", table_name="gym_rest_credits")
    op.drop_table("gym_rest_credits")
