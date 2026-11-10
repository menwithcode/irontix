from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


_engine = None
_SessionFactory: sessionmaker[Session] | None = None


def init_engine(database_url: str, echo: bool = False) -> None:
    global _engine, _SessionFactory
    _engine = create_engine(
        database_url,
        echo=echo,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={"prepare_threshold": None} if "psycopg" in database_url else {},
    )
    _SessionFactory = sessionmaker(bind=_engine, expire_on_commit=False)

    try:
        with _engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise RuntimeError(
            f"Could not connect to the database at boot ({exc}). Refusing to "
            "start with an unreachable database rather than failing silently "
            "on the first real request."
        ) from exc


def get_engine():
    if _engine is None:
        raise RuntimeError("init_engine() must be called before get_engine()")
    return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    if _SessionFactory is None:
        raise RuntimeError("init_engine() must be called before session_scope()")
    session = _SessionFactory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
