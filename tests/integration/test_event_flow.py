import asyncio
from datetime import datetime, UTC

import pytest
from fastapi.testclient import TestClient

from app.crypto import decrypt_bytes, hash_token
from app.db import session_scope
from app.main import app, handle_system_event, hub
from app.models import Account, AccountStatus, OrderStatus
from app.repository import create_order


@pytest.fixture
def client(patched_db):
    with TestClient(app) as test_client:
        yield test_client


def test_code_event_marks_order_ready(session, account_factory, key, monkeypatch, patched_db):
    account = account_factory(slot_number=1)
    with session_scope() as session:
        order = create_order(session, account, datetime.now(UTC), hash_token("t"), None)
        session.commit()
        order_id = order.id

    captured = []

    async def fake_broadcast(message):
        captured.append(message)

    monkeypatch.setattr(hub, "broadcast", fake_broadcast)

    asyncio.run(handle_system_event(account.id, 1, "code", "48291"))

    with session_scope() as session:
        refreshed = session.get(type(order), order_id)
    assert refreshed.status == OrderStatus.CODE_READY
    assert decrypt_bytes(key, refreshed.code_encrypted).decode() == "48291"
    assert captured and captured[0]["type"] == "code"
    assert captured[0]["slot"] == 1
    assert captured[0]["code"] == "48291"


def test_login_notification_sells_account(session, account_factory, key, monkeypatch, patched_db):
    account = account_factory(slot_number=1)
    with session_scope() as session:
        order = create_order(session, account, datetime.now(UTC), hash_token("t"), None)
        session.commit()
        order_id = order.id

    captured = []

    async def fake_broadcast(message):
        captured.append(message)

    monkeypatch.setattr(hub, "broadcast", fake_broadcast)

    asyncio.run(handle_system_event(account.id, 1, "login_notification", "New login"))

    with session_scope() as session:
        refreshed = session.get(type(order), order_id)
        refreshed_account = session.get(Account, account.id)
    assert refreshed.status == OrderStatus.COMPLETED
    assert refreshed_account.status == AccountStatus.SOLD
    assert refreshed_account.archived_at is not None
    assert refreshed_account.twofa_password_encrypted is None
