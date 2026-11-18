from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class ManagedRelationship(Base):
    __tablename__ = "managed_relationships"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    manager_user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    managed_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    invite_token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    pending_age: Mapped[int | None] = mapped_column(Integer)
    pending_level: Mapped[str | None] = mapped_column(String(8))
    pending_plan_code: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (
        CheckConstraint("relation_type IN ('coach','parent','friend','other')", name="rel_type_known"),
        CheckConstraint("status IN ('pending','active','paused','revoked')", name="rel_status_known"),
        CheckConstraint("pending_level IS NULL OR pending_level IN ('easy','medium','hard','pro')",
                        name="rel_pending_level_known"),
        CheckConstraint("pending_plan_code IS NULL OR pending_plan_code IN ('ppl_3day','ppl_6day')",
                        name="rel_pending_plan_known"),
    )
