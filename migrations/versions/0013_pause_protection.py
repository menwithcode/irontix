"""a personal break can protect the streak (first 7 days per 30)

Revision ID: 0013_pause_protection
Revises: 0012_gym_rest_credits
Create Date: 2026-11-16 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0013_pause_protection"
down_revision: Union[str, None] = "0012_gym_rest_credits"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # false for every break that already exists, so old breaks keep their old streak behaviour
    op.add_column("gym_pauses", sa.Column("eligible", sa.Boolean(), nullable=False, server_default=sa.text("false")))


def downgrade() -> None:
    op.drop_column("gym_pauses", "eligible")
