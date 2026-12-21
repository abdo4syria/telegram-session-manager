from datetime import datetime, timedelta, UTC

from app.crypto import encrypt_bytes, hash_token
from app.models import AccountStatus, OrderStatus
from app.repository import (
    allocate_account,
    complete_active_order_for_account,
    create_order,
    expire_stale_orders,
    get_order_for_token,
    purge_expired_codes,
    restore_twofa,
    store_code_for_account,
    strip_twofa,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def test_allocate_picks_an_available_account(session, account_factory):
    account_factory(slot_number=1)
    account_factory(slot_number=2)
    session.flush()
    chosen = allocate_account(session, NOW)
    assert chosen is not None
    assert chosen.status == AccountStatus.RESERVED


def test_allocate_returns_none_without_stock(session):
    assert allocate_account(session, NOW) is None


def test_create_order_binds_slot_and_token(session, account_factory):
    account = account_factory(slot_number=3)
    token = "secret-token"
    order = create_order(session, account, NOW, hash_token(token), client_ref="buyer-1")
    assert order.assigned_slot == 3
    assert order.status == OrderStatus.WAITING
    assert order.expires_at == NOW + timedelta(minutes=15)


def test_get_order_for_token_rejects_wrong_token(session, account_factory):
    account = account_factory(slot_number=1)
    order = create_order(session, account, NOW, hash_token("right"), None)
    assert get_order_for_token(session, order.id, "right") is not None
    assert get_order_for_token(session, order.id, "wrong") is None


def test_store_code_updates_active_order(session, account_factory, key):
    account = account_factory(slot_number=1)
    create_order(session, account, NOW, hash_token("t"), None)
    updated = store_code_for_account(session, account.id, "48291", NOW, key, 900)
    assert updated is not None
    assert updated.status == OrderStatus.CODE_READY


def test_complete_order_sells_and_archives_account(session, account_factory, key):
    account = account_factory(slot_number=1)
    create_order(session, account, NOW, hash_token("t"), None)
    completed = complete_active_order_for_account(session, account.id, NOW, 120)
    assert completed is not None
    assert completed.status == OrderStatus.COMPLETED
    session.refresh(account)
    assert account.status == AccountStatus.SOLD
    assert account.archived_at is not None
    assert account.twofa_password_encrypted is None


def test_strip_twofa_removes_password_from_account(session, account_factory, key):
    account = account_factory(slot_number=1)
    account.twofa_password_encrypted = encrypt_bytes(key, b"2fa-secret")
    session.flush()
    order = create_order(session, account, NOW, hash_token("t"), None)
    strip_twofa(session, account, order.id, NOW)
    assert account.twofa_password_encrypted is None
    assert account.twofa_pending_encrypted is not None
    assert account.twofa_removed_for_order == order.id


def test_restore_twofa_returns_password_after_failed_order(session, account_factory, key):
    account = account_factory(slot_number=1)
    account.twofa_password_encrypted = encrypt_bytes(key, b"2fa-secret")
    session.flush()
    order = create_order(session, account, NOW, hash_token("t"), None)
    strip_twofa(session, account, order.id, NOW)
    restore_twofa(session, account, order.id)
    assert account.twofa_password_encrypted is not None
    assert account.twofa_pending_encrypted is None
    assert account.twofa_removed_for_order is None


def test_expire_stale_orders_marks_expired_and_restores_twofa(session, account_factory, key):
    account = account_factory(slot_number=1)
    account.twofa_password_encrypted = encrypt_bytes(key, b"2fa-secret")
    session.flush()
    order = create_order(session, account, NOW, hash_token("t"), None)
    strip_twofa(session, account, order.id, NOW)
    count = expire_stale_orders(session, NOW + timedelta(minutes=16))
    assert count == 1
    session.refresh(order)
    assert order.status == OrderStatus.EXPIRED
    session.refresh(account)
    assert account.status == AccountStatus.AVAILABLE
    assert account.twofa_password_encrypted is not None


def test_expire_stale_orders_completes_when_code_arrived(session, account_factory, key):
    account = account_factory(slot_number=1)
    order = create_order(session, account, NOW, hash_token("t"), None)
    store_code_for_account(session, account.id, "48291", NOW, key, 900)
    expire_stale_orders(session, NOW + timedelta(minutes=16))
    session.refresh(order)
    assert order.status == OrderStatus.COMPLETED
    session.refresh(account)
    assert account.status == AccountStatus.SOLD
    assert account.archived_at is not None


def test_purge_expired_codes_clears_code(session, account_factory, key):
    account = account_factory(slot_number=1)
    create_order(session, account, NOW, hash_token("t"), None)
    store_code_for_account(session, account.id, "11111", NOW, key, 900)
    assert purge_expired_codes(session, NOW + timedelta(minutes=16)) == 1
