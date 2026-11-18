"""managed people can be paused ("Pause service") by whoever manages them

Revision ID: 0017_service_paused
Revises: 0016_set_flag_check
Create Date: 2026-11-18 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0017_service_paused"
down_revision: Union[str, None] = "0016_set_flag_check"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NAME = "rel_status_known"
INDEX = "ix_rel_managed_paused"


def upgrade() -> None:
    op.execute(f"ALTER TABLE managed_relationships DROP CONSTRAINT IF EXISTS {NAME}")
    op.execute(f"ALTER TABLE managed_relationships ADD CONSTRAINT {NAME} "
               "CHECK (status IN ('pending','active','paused','revoked'))")
    # every signed-in request of a managed person asks "is this person paused?"; the index keeps that lookup tiny
    op.execute(f"CREATE INDEX IF NOT EXISTS {INDEX} ON managed_relationships (managed_user_id) WHERE status = 'paused'")


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX}")
    op.execute("UPDATE managed_relationships SET status = 'active' WHERE status = 'paused'")
    op.execute(f"ALTER TABLE managed_relationships DROP CONSTRAINT IF EXISTS {NAME}")
    op.execute(f"ALTER TABLE managed_relationships ADD CONSTRAINT {NAME} CHECK (status IN ('pending','active','revoked'))")
