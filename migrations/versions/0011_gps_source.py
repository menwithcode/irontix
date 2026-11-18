"""gps activity source: recorded by gps or entered by hand

Revision ID: 0011_gps_source
Revises: 0010_gps_activities
Create Date: 2026-11-15 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_gps_source"
down_revision: Union[str, None] = "0010_gps_activities"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("gps_activities", sa.Column("source", sa.String(length=8), nullable=False, server_default="gps"))
    op.create_check_constraint("gpa_source_known", "gps_activities", "source IN ('gps','manual')")


def downgrade() -> None:
    op.drop_constraint("gpa_source_known", "gps_activities", type_="check")
    op.drop_column("gps_activities", "source")
