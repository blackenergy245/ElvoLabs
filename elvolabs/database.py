"""SQLAlchemy 2.x database engine and session management (PostgreSQL + SQLite fallback)."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from elvolabs.config import DATABASE_URL, IS_SQLITE

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


_engine_kwargs: dict = {"pool_pre_ping": True, "future": True}
if IS_SQLITE:
    _engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
else:
    _engine_kwargs["pool_size"] = 5
    _engine_kwargs["max_overflow"] = 10

engine = create_engine(DATABASE_URL, **_engine_kwargs)

if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def db_session() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _ensure_column_migrations() -> None:
    """Safely add newly introduced columns on existing SQLite/PostgreSQL databases without losing data."""
    from sqlalchemy import inspect

    migrations = [
        ("elvo_users", "terms_accepted_at", "TIMESTAMP" if not IS_SQLITE else "TEXT"),
        ("elvo_users", "privacy_acknowledged_at", "TIMESTAMP" if not IS_SQLITE else "TEXT"),
        ("elvo_users", "policy_version", "VARCHAR(40)" if not IS_SQLITE else "TEXT"),
        ("elvo_product_entitlements", "billing_cycle", "VARCHAR(20) NOT NULL DEFAULT 'none'" if not IS_SQLITE else "TEXT NOT NULL DEFAULT 'none'"),
        ("elvo_product_entitlements", "cancel_at_period_end", "BOOLEAN NOT NULL DEFAULT FALSE" if not IS_SQLITE else "INTEGER NOT NULL DEFAULT 0"),
        ("elvo_product_entitlements", "cancelled_at", "TIMESTAMP" if not IS_SQLITE else "TEXT"),
        ("elvo_product_subscriptions", "cancel_at_period_end", "BOOLEAN NOT NULL DEFAULT FALSE" if not IS_SQLITE else "INTEGER NOT NULL DEFAULT 0"),
        ("elvo_product_subscriptions", "cancelled_at", "TIMESTAMP" if not IS_SQLITE else "TEXT"),
    ]
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, col, ddl in migrations:
            if table not in existing_tables:
                continue
            cols = {c["name"] for c in inspector.get_columns(table)}
            if col not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))


def init_elvolabs_db() -> None:
    """Create all ElvoLabs tables if they do not exist and apply safe additive column migrations."""
    from elvolabs import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_column_migrations()
    logger.info("ElvoLabs database initialized (%s)", "SQLite" if IS_SQLITE else "PostgreSQL")


def check_db_health() -> tuple[bool, str]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "sqlite" if IS_SQLITE else "postgresql"
    except Exception as exc:
        logger.error("Database health check failed: %s", type(exc).__name__)
        return False, type(exc).__name__
