from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.db import Base


class AdminAudit(Base):
    __tablename__ = "admin_audit"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    admin_user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (Index("ix_admin_audit_ts", "ts"),)


class ServerMetric(Base):
    __tablename__ = "server_metrics"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    cpus: Mapped[int] = mapped_column(Integer, nullable=False)
    cpu_pct: Mapped[float] = mapped_column(Float, nullable=False)
    mem_pct: Mapped[float] = mapped_column(Float, nullable=False)
    mem_used_mb: Mapped[int] = mapped_column(Integer, nullable=False)
    swap_pct: Mapped[float] = mapped_column(Float, nullable=False)
    disk_pct: Mapped[float] = mapped_column(Float, nullable=False)
    load1: Mapped[float] = mapped_column(Float, nullable=False)
    load5: Mapped[float] = mapped_column(Float, nullable=False)
    db_conns: Mapped[int | None] = mapped_column(Integer)
    db_max: Mapped[int | None] = mapped_column(Integer)
    redis_mb: Mapped[float | None] = mapped_column(Float)
    req_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    req_4xx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    req_5xx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_ms: Mapped[float | None] = mapped_column(Float)
    p95_ms: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (Index("ix_server_metrics_ts", "ts"),)
