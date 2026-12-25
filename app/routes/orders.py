from __future__ import annotations

import secrets
import uuid
from datetime import datetime, UTC

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.crypto import hash_token
from app.db import session_scope
from app.models import Account, AccountStatus, Order, OrderStatus, User
from app.repository import (
    allocate_account,
    as_utc,
    create_order,
    get_order_for_token,
    mark_account_sold,
    record_audit,
    release_account,
    refund_balance,
    restore_twofa,
    strip_twofa,
)

router = APIRouter(prefix="/api/v1", tags=["orders"])


class OrderCreate(BaseModel):
    client_ref: str | None = Field(default=None, max_length=120)
    user_id: str | None = Field(default=None, max_length=120)
    price: int = Field(default=0, ge=0)


def _now() -> datetime:
    return datetime.now(UTC)


def _serialize(order: Order, code: str | None) -> dict:
    payload = {
        "order_id": str(order.id),
        "assigned_slot": order.assigned_slot,
        "status": order.status.value,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "expires_at": order.expires_at.isoformat(),
        "completed_at": order.completed_at.isoformat() if order.completed_at else None,
        "login_detected_at": (
            order.login_detected_at.isoformat() if order.login_detected_at else None
        ),
    }
    if code is not None:
        payload["code"] = code
        payload["code_expires_at"] = (
            order.code_expires_at.isoformat() if order.code_expires_at else None
        )
    return payload


@router.post("/orders", status_code=201)
def create_new_order(
    payload: OrderCreate | None = None
) -> dict:
    now = _now()
    with session_scope() as session:
        account = allocate_account(session, now)
        if account is None:
            raise HTTPException(
                status_code=409,
                detail={"error": "no_available_account", "retry_after": 30},
            )
        user_id = None
        if payload and payload.user_id:
            try:
                user_id = uuid.UUID(payload.user_id)
            except ValueError:
                user_id = None
        account.monitoring_enabled = True
        token = secrets.token_urlsafe(32)
        order = create_order(
            session,
            account,
            now,
            hash_token(token),
            payload.client_ref if payload else None,
            user_id=user_id,
            price=payload.price if payload else 0,
        )
        strip_twofa(session, account, order.id, now)
        record_audit(session, "api", "order.created", account_id=account.id, order_id=order.id)
        record_audit(
            session, "api", "account.twofa.removed", account_id=account.id, order_id=order.id
        )
        response = {
            "order_id": str(order.id),
            "order_token": token,
            "assigned_slot": order.assigned_slot,
            "status": order.status.value,
            "created_at": now.isoformat(),
            "expires_at": order.expires_at.isoformat(),
            "poll_url": f"/api/v1/orders/{order.id}",
        }
    return response


@router.get("/orders/{order_id}")
def read_order(order_id: uuid.UUID, x_order_token: str = Header(default="")) -> dict:
    settings = get_settings()
    now = _now()
    with session_scope() as session:
        order = get_order_for_token(session, order_id, x_order_token)
        if order is None:
            raise HTTPException(status_code=403, detail="invalid order token")

        expires_at = as_utc(order.expires_at)
        if (
            order.status in (OrderStatus.WAITING, OrderStatus.CODE_READY)
            and expires_at is not None
            and expires_at <= now
        ):
            account = session.get(Account, order.account_id)
            if order.code is not None:
                # The code arrived before the TTL, so the order is fulfilled.
                order.status = OrderStatus.COMPLETED
                order.completed_at = now
                if account is not None:
                    mark_account_sold(session, account, now)
                    account.monitoring_enabled = False
            else:
                order.status = OrderStatus.EXPIRED
                if account is not None:
                    restore_twofa(session, account, order.id)
                    if account.status == AccountStatus.RESERVED:
                        release_account(session, account)
                    account.monitoring_enabled = False

        code = None
        code_expires_at = as_utc(order.code_expires_at)
        if order.code is not None and code_expires_at and code_expires_at > now:
            code = order.code
        elif order.code is not None:
            order.code = None
            order.code_expires_at = None

        return _serialize(order, code)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: uuid.UUID, x_order_token: str = Header(default="")) -> dict:
    now = _now()
    with session_scope() as session:
        order = get_order_for_token(session, order_id, x_order_token)
        if order is None:
            raise HTTPException(status_code=403, detail="invalid order token")

        if order.status in (OrderStatus.WAITING, OrderStatus.CODE_READY):
            order.status = OrderStatus.CANCELLED
            order.completed_at = now
            order.code = None
            order.code_expires_at = None
            account = session.get(Account, order.account_id)
            if account is not None:
                restore_twofa(session, account, order.id)
                release_account(session, account)
                account.monitoring_enabled = False
            if order.user_id is not None and order.price > 0:
                user = session.get(User, order.user_id)
                if user is not None:
                    refund_balance(session, user, order.price)
            record_audit(
                session, "api", "order.cancelled", account_id=order.account_id, order_id=order.id
            )

        return _serialize(order, None)