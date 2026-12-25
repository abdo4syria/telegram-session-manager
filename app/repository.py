from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, UTC

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.crypto import tokens_match
from app.models import Account, AccountStatus, AuditLog, Order, OrderStatus, User

ACTIVE_ORDER_STATUSES = (OrderStatus.WAITING, OrderStatus.CODE_READY)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def allocate_account(session: Session, now: datetime) -> Account | None:
    stmt = (
        select(Account)
        .where(Account.status == AccountStatus.AVAILABLE)
        .order_by(Account.slot_number)
        .with_for_update(skip_locked=True)
    )
    candidates = list(session.execute(stmt).scalars().all())
    if not candidates:
        return None
    account = random.choice(candidates)
    account.status = AccountStatus.RESERVED
    account.reserved_until = now + timedelta(seconds=get_settings().order_ttl_seconds)
    account.updated_at = now
    session.flush()
    return account


def strip_twofa(session: Session, account: Account, order_id: uuid.UUID, now: datetime) -> None:
    account.twofa_pending = account.twofa_password
    account.twofa_password = None
    account.twofa_removed_at = now
    account.twofa_removed_for_order = order_id
    session.flush()


def restore_twofa(session: Session, account: Account, order_id: uuid.UUID) -> None:
    if account.twofa_removed_for_order != order_id:
        return
    account.twofa_password = account.twofa_pending
    account.twofa_pending = None
    account.twofa_removed_at = None
    account.twofa_removed_for_order = None
    session.flush()


def mark_account_sold(session: Session, account: Account, now: datetime) -> None:
    account.status = AccountStatus.SOLD
    account.archived_at = now
    account.reserved_until = None
    account.twofa_password = None
    account.twofa_pending = None
    session.flush()


def release_account(session: Session, account: Account) -> None:
    account.status = AccountStatus.AVAILABLE
    account.reserved_until = None


def remove_twofa(session: Session, account: Account) -> None:
    account.twofa_password = None
    account.twofa_pending = None
    account.twofa_enabled = False
    account.twofa_removed_at = datetime.now(UTC)
    account.twofa_removed_for_order = None
    session.flush()


def create_order(session: Session, account: Account, now: datetime, token_hash: bytes, client_ref: str | None, user_id: uuid.UUID | None = None, price: int = 0) -> Order:
    order = Order(id=uuid.uuid4(), account_id=account.id, user_id=user_id, assigned_slot=account.slot_number, order_token_hash=token_hash, status=OrderStatus.WAITING, client_ref=client_ref, price=price, created_at=now, expires_at=now + timedelta(seconds=get_settings().order_ttl_seconds))
    session.add(order)
    session.flush()
    return order


def store_code_for_account(session: Session, account_id: uuid.UUID, code: str, now: datetime, ttl_seconds: int) -> Order | None:
    stmt = (select(Order).where(Order.account_id == account_id, Order.status.in_(ACTIVE_ORDER_STATUSES)).order_by(Order.created_at.desc()).limit(1))
    order = session.execute(stmt).scalar_one_or_none()
    account = session.get(Account, account_id)
    if account is not None:
        account.last_code = code
        account.last_code_received_at = now
    if order is None:
        return None
    order.code = code
    order.twofa_password = account.twofa_password or account.twofa_pending
    order.code_received_at = now
    order.code_expires_at = now + timedelta(seconds=ttl_seconds)
    order.status = OrderStatus.CODE_READY
    session.flush()
    return order


def complete_active_order_for_account(session: Session, account_id: uuid.UUID, now: datetime, grace_seconds: int) -> Order | None:
    stmt = (select(Order).where(Order.account_id == account_id, Order.status.in_(ACTIVE_ORDER_STATUSES)).order_by(Order.created_at.desc()).limit(1))
    order = session.execute(stmt).scalar_one_or_none()
    if order is None:
        return None
    order.status = OrderStatus.COMPLETED
    order.login_detected_at = now
    order.completed_at = now
    if order.code is not None:
        order.code_expires_at = now + timedelta(seconds=grace_seconds)
    account = session.get(Account, account_id)
    if account is not None:
        mark_account_sold(session, account, now)
        account.monitoring_enabled = False
    if order.user_id is not None and order.price > 0:
        user = session.get(User, order.user_id)
        if user is not None:
            deduct_balance(session, user, order.price)
    session.flush()
    return order


def get_order_for_token(session: Session, order_id: uuid.UUID, token: str) -> Order | None:
    order = session.get(Order, order_id)
    if order is None:
        return None
    if not tokens_match(token, order.order_token_hash):
        return None
    return order


def expire_stale_orders(session: Session, now: datetime) -> int:
    stmt = select(Order).where(Order.status.in_(ACTIVE_ORDER_STATUSES), Order.expires_at <= now)
    orders = list(session.execute(stmt).scalars().all())
    for order in orders:
        account = session.get(Account, order.account_id)
        if order.code is not None:
            order.status = OrderStatus.COMPLETED
            order.completed_at = now
            if account is not None:
                mark_account_sold(session, account, now)
                account.monitoring_enabled = False
            if order.user_id is not None and order.price > 0:
                user = session.get(User, order.user_id)
                if user is not None:
                    deduct_balance(session, user, order.price)
            continue
        order.status = OrderStatus.EXPIRED
        if account is not None:
            restore_twofa(session, account, order.id)
            if account.status == AccountStatus.RESERVED:
                release_account(session, account)
            account.monitoring_enabled = False
        if order.user_id is not None and order.price > 0:
            user = session.get(User, order.user_id)
            if user is not None:
                refund_balance(session, user, order.price)
    session.flush()
    return len(orders)


def purge_expired_codes(session: Session, now: datetime) -> int:
    stmt = select(Order).where(Order.code.is_not(None), Order.code_expires_at.is_not(None), Order.code_expires_at <= now)
    orders = list(session.execute(stmt).scalars().all())
    for order in orders:
        order.code = None
        order.code_expires_at = None
    session.flush()
    return len(orders)


def record_audit(session: Session, actor: str, action: str, account_id: uuid.UUID | None = None, order_id: uuid.UUID | None = None, details: str | None = None) -> None:
    session.add(AuditLog(id=uuid.uuid4(), actor=actor, action=action, account_id=account_id, order_id=order_id, details=details))
    session.flush()


def deduct_balance(session: Session, user: User, amount: int) -> bool:
    if user.balance < amount:
        return False
    user.balance -= amount
    session.flush()
    return True


def refund_balance(session: Session, user: User, amount: int) -> None:
    user.balance += amount
    session.flush()