"""remember on the server that a person has seen the feature tour

Revision ID: 0018_tour_seen
Revises: 0017_service_paused
Create Date: 2026-11-19 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0018_tour_seen"
down_revision: Union[str, None] = "0017_service_paused"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE gym_profiles ADD COLUMN IF NOT EXISTS tour_seen_at TIMESTAMP WITH TIME ZONE")
    # everyone who already has an account counts as having seen it: nobody gets the tour by surprise after this release
    op.execute("UPDATE gym_profiles SET tour_seen_at = now() WHERE tour_seen_at IS NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE gym_profiles DROP COLUMN IF EXISTS tour_seen_at")
