"""SQLAlchemy engine and session management.

Zero-config local default: `sqlite:///data/advisor.db` (WAL mode + busy timeout).
Cloud mode: set `DATABASE_URL` to any PostgreSQL connection string (e.g. Neon Free Tier).
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = ROOT / "data" / "advisor.db"

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None
_current_url: str | None = None
_initialized_url: str | None = None


def get_database_url() -> str:
    raw = (os.getenv("DATABASE_URL") or "").strip()
    if not raw:
        DEFAULT_SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{DEFAULT_SQLITE_PATH}"
    # Normalize standard Postgres URLs for psycopg v3 driver.
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://") and "+psycopg" not in raw.split("://", 1)[0]:
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


def get_engine(url: str | None = None) -> Engine:
    global _engine, _SessionLocal, _current_url
    target = url or get_database_url()
    if _engine is not None and _current_url == target:
        return _engine

    is_sqlite = target.startswith("sqlite:")
    kwargs: dict = {"future": True, "pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 5
        kwargs["pool_recycle"] = 300

    eng = create_engine(target, **kwargs)
    if is_sqlite:
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _conn_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute("PRAGMA busy_timeout=30000;")
            cur.close()

    _engine = eng
    _current_url = target
    _SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    return eng


def reset_engine() -> None:
    """Dispose cached engine (used in tests when switching DATABASE_URL)."""
    global _engine, _SessionLocal, _current_url, _initialized_url
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None
    _current_url = None
    _initialized_url = None


def init_db(url: str | None = None) -> Engine:
    global _initialized_url
    target = url or get_database_url()
    eng = get_engine(target)
    if _initialized_url != target:
        from db.models import Base

        Base.metadata.create_all(bind=eng)
        _initialized_url = target
    return eng


def vacuum_if_sqlite(url: str | None = None) -> bool:
    """Run SQLite VACUUM outside a transaction to reclaim disk space after deletions."""
    target = url or get_database_url()
    if not target.startswith("sqlite:"):
        return False
    eng = get_engine(target)
    with eng.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("VACUUM")
    return True


@contextmanager
def get_session(url: str | None = None) -> Iterator[Session]:
    init_db(url)
    assert _SessionLocal is not None
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
