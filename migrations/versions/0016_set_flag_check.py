"""the set-log flag check the model declares but no migration created

Revision ID: 0016_set_flag_check
Revises: 0015_levels
Create Date: 2026-11-17 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0016_set_flag_check"
down_revision: Union[str, None] = "0015_levels"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NAME = "gsl_flag_known"


def upgrade() -> None:
    # A database that already has the check (one built from the models) is left alone.
    op.execute(f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{NAME}') THEN
                ALTER TABLE gym_set_logs ADD CONSTRAINT {NAME} CHECK (flag IS NULL OR flag IN ('light','heavy'));
            END IF;
        END $$;""")


def downgrade() -> None:
    op.execute(f"ALTER TABLE gym_set_logs DROP CONSTRAINT IF EXISTS {NAME}")
