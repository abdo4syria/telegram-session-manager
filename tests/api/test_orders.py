import uuid
from datetime import datetime, UTC

import pytest
from fastapi.testclient import TestClient

from app.crypto import encrypt_bytes, hash_token
from app.db import session_scope
from app.main import app
from app.models import Account, AccountStatus
from app.repository import create_order


@pytest.fixture
def client(patched_db, clean_stock):
    with TestClient(app) as test_client:
        yield test_client


def _seed_account(slot_number: int = 1, with_twofa: bool = False) -> Account:
    with session_scope() as session:
        account = Account(
            id=uuid.uuid4(),
            slot_number=slot_number,
            session_encrypted=encrypt_bytes(b"k" * 32, b"session"),
            twofa_password_encrypted=(
                encrypt_bytes(b"k" * 32, b"2fa-secret") if with_twofa else None
            ),
            status=AccountStatus.AVAILABLE,
        )
        session.add(account)
        session.flush()
        session.expunge(account)
        return account


def test_create_order_requires_api_key(client):
    response = client.post("/api/v1/orders")
    assert response.status_code == 401


def test_create_order_allocates_slot(client):
    _seed_account(slot_number=2)
    response = client.post(
        "/api/v1/orders",
        headers={"X-API-Key": "purchase-key"},
        json={"client_ref": "buyer"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["assigned_slot"] == 2
    assert body["status"] == "waiting"
    assert len(body["order_token"]) > 20


def test_create_order_removes_twofa_password(client):
    account = _seed_account(slot_number=3, with_twofa=True)

    response = client.post("/api/v1/orders", headers={"X-API-Key": "purchase-key"})
    assert response.status_code == 201

    with session_scope() as session:
        refreshed = session.get(Account, account.id)
        assert refreshed.twofa_password_encrypted is None
        assert refreshed.twofa_pending_encrypted is not None


def test_create_order_returns_409_without_stock(client):
    response = client.post("/api/v1/orders", headers={"X-API-Key": "purchase-key"})
    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "no_available_account"


def test_get_order_rejects_wrong_token(client):
    account = _seed_account()
    with session_scope() as session:
        order = create_order(session, account, datetime.now(UTC), hash_token("right"), None)
        order_id = order.id

    response = client.get(f"/api/v1/orders/{order_id}", headers={"X-Order-Token": "wrong"})
    assert response.status_code == 403


def test_get_order_returns_status(client):
    account = _seed_account()
    with session_scope() as session:
        order = create_order(session, account, datetime.now(UTC), hash_token("right"), None)
        order_id = order.id

    response = client.get(f"/api/v1/orders/{order_id}", headers={"X-Order-Token": "right"})
    assert response.status_code == 200
    assert response.json()["status"] == "waiting"


def test_cancel_order_releases_stock(client):
    account = _seed_account(slot_number=4, with_twofa=True)
    response = client.post("/api/v1/orders", headers={"X-API-Key": "purchase-key"})
    order_id = response.json()["order_id"]
    order_token = response.json()["order_token"]

    cancel = client.post(
        f"/api/v1/orders/{order_id}/cancel",
        headers={"X-Order-Token": order_token},
    )
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"

    with session_scope() as session:
        refreshed = session.get(Account, account.id)
        assert refreshed.status == AccountStatus.AVAILABLE
        assert refreshed.twofa_password_encrypted is not None
