from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.db import Base

LEVELS = ("easy", "medium", "hard", "pro")
CATEGORIES = ("push", "pull", "legs")
PLAN_CODES = ("ppl_3day", "ppl_6day")


class GymExercise(Base):
    __tablename__ = "gym_exercises"

    exercise_id: Mapped[str] = mapped_column(String(8), primary_key=True)
    exercise_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(8), nullable=False)
    muscle_group: Mapped[str] = mapped_column(String(16), nullable=False)
    sub_muscle: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    secondary_muscles: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    equipment: Mapped[str] = mapped_column(String(32), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(16), nullable=False)
    load_type: Mapped[str] = mapped_column(String(24), nullable=False)
    per_side: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    start_weight_kg: Mapped[float | None] = mapped_column(Numeric(6, 2))
    levelup_weight_kg: Mapped[float | None] = mapped_column(Numeric(6, 2))
    has_gif: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_curated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    review_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        CheckConstraint("category IN ('push','pull','legs')", name="gx_category_known"),
        CheckConstraint("level IN ('easy','medium','hard','pro')", name="gx_level_known"),
        CheckConstraint("levelup_weight_kg IS NULL OR start_weight_kg IS NULL "
                        "OR levelup_weight_kg > start_weight_kg", name="gx_ceiling_above_start"),
        Index("ix_gx_group_level", "muscle_group", "level"),
        Index("ix_gx_curated", "is_curated", "category"),
    )

    @property
    def gif_url(self) -> str | None:
        return f"/static/exercisedb_gifs/{self.exercise_id}.gif" if self.has_gif else None

    @property
    def steps(self) -> list[str]:
        return [s.strip() for s in self.instructions.split("|") if s.strip()]

    @property
    def is_assisted(self) -> bool:
        return self.start_weight_kg is None and "assist" in self.name.lower()


class GymProfile(Base):
    __tablename__ = "gym_profiles"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    level: Mapped[str] = mapped_column(String(8), nullable=False, default="easy")
    plan_code: Mapped[str] = mapped_column(String(16), nullable=False, default="ppl_3day")
    age: Mapped[int | None] = mapped_column(Integer)
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("level IN ('easy','medium','hard','pro')", name="gp_level_known"),
        CheckConstraint("plan_code IN ('ppl_3day','ppl_6day')", name="gp_plan_known"),
        CheckConstraint("age IS NULL OR age BETWEEN 1 AND 120", name="gp_age_sane"),
    )


class GymPlanEntry(Base):
    __tablename__ = "gym_plan_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    day_category: Mapped[str] = mapped_column(String(8), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    exercise_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("gym_exercises.exercise_id"), nullable=False)
    sets: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    target_reps: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    working_weight_kg: Mapped[float | None] = mapped_column(Numeric(6, 2))
    ceiling_reached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ceiling_dismissed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    snap_date: Mapped[date | None] = mapped_column(Date)
    snap_target_reps: Mapped[int | None] = mapped_column(Integer)
    snap_weight: Mapped[float | None] = mapped_column(Numeric(6, 2))
    snap_ceiling_reached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snap_ceiling_dismissed: Mapped[bool | None] = mapped_column(Boolean)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    added_week: Mapped[date | None] = mapped_column(Date)
    last_review_week: Mapped[date | None] = mapped_column(Date)
    adjust_note: Mapped[str | None] = mapped_column(String(240))
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "exercise_id", name="uq_gpe_user_exercise"),
        CheckConstraint("day_category IN ('push','pull','legs')", name="gpe_category_known"),
        CheckConstraint("sets >= 1", name="gpe_sets_positive"),
        CheckConstraint("target_reps BETWEEN 1 AND 50", name="gpe_reps_sane"),
        Index("ix_gpe_user_day", "user_id", "day_category", "position"),
    )


class GymSetLog(Base):
    __tablename__ = "gym_set_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    exercise_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("gym_exercises.exercise_id"), nullable=False)
    logged_on: Mapped[date] = mapped_column(Date, nullable=False)
    set_number: Mapped[int] = mapped_column(Integer, nullable=False)
    reps: Mapped[int] = mapped_column(Integer, nullable=False)
    weight_kg: Mapped[float | None] = mapped_column(Numeric(6, 2))
    flag: Mapped[str | None] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("flag IS NULL OR flag IN ('light','heavy')", name="gsl_flag_known"),
        CheckConstraint("reps BETWEEN 1 AND 100", name="gsl_reps_sane"),
        CheckConstraint("weight_kg IS NULL OR (weight_kg >= 0 AND weight_kg <= 1000)", name="gsl_weight_sane"),
        Index("ix_gsl_user_ex_day", "user_id", "exercise_id", "logged_on"),
    )


class GymRecoveryLog(Base):
    __tablename__ = "gym_recovery_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    logged_on: Mapped[date] = mapped_column(Date, nullable=False)
    exercise_ids: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "logged_on", name="uq_grl_user_day"),
        Index("ix_grl_user_day", "user_id", "logged_on"),
    )


class GymWaterLog(Base):
    __tablename__ = "gym_water_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    logged_on: Mapped[date] = mapped_column(Date, nullable=False)
    glasses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("user_id", "logged_on", name="uq_gwl_user_day"),
        CheckConstraint("glasses BETWEEN 0 AND 30", name="gwl_glasses_sane"),
    )


class GymPause(Base):
    __tablename__ = "gym_pauses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    start_on: Mapped[date] = mapped_column(Date, nullable=False)
    end_on: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)

    __table_args__ = (
        CheckConstraint("reason IN ('injured','sick','travelling','busy','other')", name="gpz_reason_known"),
        Index("ix_gpz_user", "user_id", "start_on"),
    )


class GymWeeklyReview(Base):
    __tablename__ = "gym_weekly_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    exercise_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("gym_exercises.exercise_id"), nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    sessions_done: Mapped[int] = mapped_column(Integer, nullable=False)
    sessions_expected: Mapped[int] = mapped_column(Integer, nullable=False)
    adherence_pct: Mapped[float] = mapped_column(Numeric(6, 1), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    old_target_reps: Mapped[int] = mapped_column(Integer, nullable=False)
    new_target_reps: Mapped[int] = mapped_column(Integer, nullable=False)
    old_weight_kg: Mapped[float | None] = mapped_column(Numeric(6, 2))
    new_weight_kg: Mapped[float | None] = mapped_column(Numeric(6, 2))
    reason: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "exercise_id", "week_start", name="uq_gwr_user_ex_week"),
        Index("ix_gwr_user_week", "user_id", "week_start"),
    )


class GymRecoveryWeek(Base):
    __tablename__ = "gym_recovery_weeks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "week_start", name="uq_grw_user_week"),)
