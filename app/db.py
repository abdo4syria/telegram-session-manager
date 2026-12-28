from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, future=True)


@lru_cache(maxsize=1)
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def ensure_order_columns() -> None:
    """Add columns missing from pre-existing orders tables (no Alembic in this project)."""
    columns = [
        "user_id UUID REFERENCES users(id)",
        "price INTEGER DEFAULT 0",
        "twofa_password VARCHAR",
        "code_expires_at TIMESTAMP WITH TIME ZONE",
        "code_received_at TIMESTAMP WITH TIME ZONE",
        "login_detected_at TIMESTAMP WITH TIME ZONE",
        "client_ref VARCHAR(120)",
        "completed_at TIMESTAMP WITH TIME ZONE",
    ]
    with session_scope() as session:
        for column in columns:
            session.execute(
                text(f"ALTER TABLE orders ADD COLUMN IF NOT EXISTS {column}")
            )
        session.commit()


def ensure_account_columns() -> None:
    """Add columns missing from pre-existing accounts tables (no Alembic in this project)."""
    columns = [
        "twofa_enabled BOOLEAN DEFAULT FALSE",
        "twofa_removed_at TIMESTAMP WITH TIME ZONE",
        "twofa_removed_for_order UUID",
    ]
    with session_scope() as session:
        for column in columns:
            session.execute(
                text(f"ALTER TABLE accounts ADD COLUMN IF NOT EXISTS {column}")
            )
        session.commit()


def init_db() -> None:
    Base.metadata.create_all(bind=get_engine())
    ensure_order_columns()
    ensure_account_columns()


@contextmanager
def session_scope() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session
