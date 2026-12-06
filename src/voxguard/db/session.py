"""SQLAlchemy 2.x engine and session configuration.

Configured with prepare_threshold=None for Supabase PgBouncer transaction-pooler
compatibility (no server-side prepared statements, no session advisory locks).
"""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from voxguard.config import get_settings


def build_engine(
    database_url: str | None = None,
    *,
    pool_size: int | None = None,
    max_overflow: int | None = None,
) -> Engine:
    settings = get_settings()
    url = database_url or settings.sqlalchemy_database_url
    return create_engine(
        url,
        pool_size=pool_size if pool_size is not None else settings.DB_POOL_SIZE,
        max_overflow=max_overflow if max_overflow is not None else settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        connect_args={"prepare_threshold": None},
    )


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return build_engine()


def SessionLocal() -> Session:
    """Create a new transactional SQLAlchemy Session."""
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a DB session and closing it cleanly."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
