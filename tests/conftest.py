from __future__ import annotations

import base64
import os
import sys
import uuid

import pytest

# Ensure the app package is importable when running tests from any directory
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.crypto import encrypt_bytes  # noqa: E402
from app.models import Account, AccountStatus, Base  # noqa: E402


@pytest.fixture(autouse=True)
def test_env(monkeypatch):
    """Provide a complete environment so settings-dependent code paths work."""
    values = {
        "DATABASE_URL": "postgresql+psycopg://u:p@localhost/db",
        "API_ID": "12345",
        "API_HASH": "0123456789abcdef0123456789abcdef",
        "ENCRYPTION_KEY": base64.b64encode(b"k" * 32).decode(),
        "ADMIN_PASSWORD": "admin-pass",
        "SESSION_SECRET": "session-secret",
        "PURCHASE_API_KEY": "purchase-key",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)

    from app.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _database_url() -> str:
    """Use the Postgres test database when available, otherwise a local SQLite file.

    CI runs against Postgres because `FOR UPDATE SKIP LOCKED` needs it; SQLite is
    only a local fallback that exercises the same business rules (the locking
    clause is ignored by the SQLite dialect).
    """
    return os.environ.get("TEST_DATABASE_URL") or "sqlite+pysqlite:///./.test_sessions.db"


@pytest.fixture(scope="session")
def engine():
    from sqlalchemy import create_engine

    test_engine = create_engine(_database_url(), pool_pre_ping=True, future=True)
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield test_engine
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def clean_stock(engine):
    """Start every test from an empty stock so slot numbers stay unique."""
    from sqlalchemy import delete
    from sqlalchemy.orm import sessionmaker

    from app.models import Account, AuditLog, Order, Product

    local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = local()
    try:
        db.execute(delete(AuditLog))
        db.execute(delete(Order))
        db.execute(delete(Account))
        db.execute(delete(Product))
        db.commit()
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture
def session(engine, clean_stock):
    from sqlalchemy.orm import sessionmaker

    local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = local()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture(autouse=True)
def patch_db_engine(engine, monkeypatch):
    """Point the application at the test database for every test (including
    TestClient lifespan, which otherwise tries to connect to real Postgres)."""
    from app import db

    monkeypatch.setattr(db, "get_engine", lambda: engine)
    db.get_sessionmaker.cache_clear()
    yield
    db.get_sessionmaker.cache_clear()


@pytest.fixture
def patched_db(engine, patch_db_engine):
    """Kept for readability in tests that want to name the dependency explicitly."""
    yield engine


@pytest.fixture
def key() -> bytes:
    return b"k" * 32


@pytest.fixture
def account_factory(session, key):
    def _make(slot_number: int = 1, status: AccountStatus = AccountStatus.AVAILABLE) -> Account:
        account = Account(
            id=uuid.uuid4(),
            slot_number=slot_number,
            session_encrypted=encrypt_bytes(key, b"session"),
            status=status,
        )
        session.add(account)
        session.flush()
        session.commit()
        return account

    return _make
