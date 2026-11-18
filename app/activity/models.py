from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.db import Base

KINDS = ("run", "walk", "cycle")


class GpsActivity(Base):
    """One recorded run, walk or cycle. The route is a thinned list of [lat, lon, seconds_from_start]."""
    __tablename__ = "gps_activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="gps", server_default="gps")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    logged_on: Mapped[date] = mapped_column(Date, nullable=False)
    duration_s: Mapped[int] = mapped_column(Integer, nullable=False)
    moving_s: Mapped[int] = mapped_column(Integer, nullable=False)
    gap_s: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    distance_m: Mapped[int] = mapped_column(Integer, nullable=False)
    route: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("kind IN ('run','walk','cycle')", name="gpa_kind_known"),
        CheckConstraint("source IN ('gps','manual')", name="gpa_source_known"),
        CheckConstraint("duration_s >= 0 AND moving_s >= 0 AND gap_s >= 0 AND distance_m >= 0", name="gpa_nonnegative"),
        UniqueConstraint("user_id", "client_id", name="uq_gpa_user_client"),
        Index("ix_gpa_user_day", "user_id", "logged_on"),
    )
