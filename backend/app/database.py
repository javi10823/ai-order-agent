"""SQLAlchemy engine/session factory with SQLite pragmas (WAL, busy_timeout, FK)."""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker


log = logging.getLogger("app.database")


def _load_sqlite_vec(dbapi_conn) -> None:  # noqa: ANN001
    """Load the sqlite-vec extension (M4 policy search). Never fatal: only policy search needs it."""
    try:
        import sqlite_vec  # noqa: PLC0415

        dbapi_conn.enable_load_extension(True)
        sqlite_vec.load(dbapi_conn)
        dbapi_conn.enable_load_extension(False)
    except Exception as e:  # noqa: BLE001
        log.warning("sqlite-vec not loaded; policy search unavailable: %s", e)


def make_engine(path: str) -> Engine:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{path}",
        connect_args={"check_same_thread": False, "timeout": 5},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()
        _load_sqlite_vec(dbapi_conn)

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    from app.domain.models import Base

    Base.metadata.create_all(engine)
