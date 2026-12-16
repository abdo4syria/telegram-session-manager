from __future__ import annotations

import json
import uuid
from datetime import datetime, UTC

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.bundle import InvalidBundle, parse_bundle
from app.config import get_settings
from app.crypto import decrypt_bytes, encrypt_bytes
from app.db import session_scope
from app.models import Account, AccountStatus, Order
from app.repository import record_audit, release_account
from app.security import is_admin
from app.session_tools import InvalidSessionFile, session_file_to_string

router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory="app/templates")


def _require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(status_code=401, detail="admin authentication required")


@router.get("", response_class=HTMLResponse)
def dashboard(request: Request):
    if not is_admin(request):
        return RedirectResponse("/login", status_code=302)
    with session_scope() as session:
        accounts = list(
            session.execute(
                select(Account)
                .where(Account.status != AccountStatus.SOLD)
                .order_by(Account.slot_number)
            ).scalars()
        )
        orders = list(
            session.execute(select(Order).order_by(Order.created_at.desc()).limit(50)).scalars()
        )
        context = {
            "accounts": accounts,
            "orders": orders,
            "stock_size": get_settings().stock_size,
        }
    response = templates.TemplateResponse(request=request, name="dashboard.html", context=context)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/accounts/upload", status_code=201)
async def upload_account(
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    label: str | None = Form(default=None),
) -> dict:
    _require_admin(request)
    data = await file.read()
    try:
        bundles = parse_bundle(data)
    except InvalidBundle as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = get_settings()
    prepared = []
    for bundle in bundles:
        try:
            string_session = session_file_to_string(bundle.session_bytes)
        except InvalidSessionFile as exc:
            raise HTTPException(status_code=400, detail=f"{bundle.phone}: {exc}") from exc
        prepared.append((bundle, string_session))

    created = []
    with session_scope() as session:
        used = {row for row in session.execute(select(Account.slot_number)).scalars()}
        free_slots = [n for n in range(1, settings.stock_size + 1) if n not in used]
        if len(prepared) > len(free_slots):
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "bundle_exceeds_stock",
                    "message": "ZIP contains more accounts than available stock slots",
                    "bundle_count": len(prepared),
                    "available_slots": len(free_slots),
                    "stock_size": settings.stock_size,
                },
            )

        for bundle, string_session in prepared:
            slot = free_slots[0]
            free_slots.pop(0)
            account = Account(
                id=uuid.uuid4(),
                slot_number=slot,
                label=label or bundle.phone,
                phone=bundle.phone,
                session_encrypted=encrypt_bytes(
                    settings.encryption_key, string_session.encode("utf-8")
                ),
                twofa_password_encrypted=encrypt_bytes(
                    settings.encryption_key, bundle.twofa_password.encode("utf-8")
                ),
                twofa_enabled=bundle.twofa_enabled,
                metadata_json=json.dumps(bundle.metadata, ensure_ascii=False),
                status=AccountStatus.AVAILABLE,
            )
            session.add(account)
            session.flush()
            record_audit(session, "admin", "account.uploaded", account_id=account.id)
            created.append({"slot_number": account.slot_number, "phone": bundle.phone})

    return {"created": created, "count": len(created)}


@router.post("/accounts/{account_id}/check")
async def check_account(account_id: uuid.UUID, request: Request):
    _require_admin(request)
    settings = get_settings()
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        string_session = decrypt_bytes(settings.encryption_key, account.session_encrypted).decode(
            "utf-8"
        )
        manager = getattr(request.app.state, "session_manager", None)
        if manager is None:
            raise HTTPException(status_code=503, detail="telethon manager not started")
        try:
            info = await manager.check_account(account.id, string_session)
        except Exception as exc:
            account.status = AccountStatus.INVALID
            account.last_error = type(exc).__name__
            account.last_checked_at = datetime.now(UTC)
            raise HTTPException(status_code=409, detail="session is not valid") from exc
        account.telegram_user_id = info["telegram_user_id"]
        account.phone = info["phone"]
        account.username = info["username"]
        account.status = AccountStatus.AVAILABLE
        account.last_error = None
        account.last_checked_at = datetime.now(UTC)
        return info


@router.post("/accounts/{account_id}/monitor")
def set_monitoring(account_id: uuid.UUID, request: Request, enabled: bool = Form(default=True)):
    _require_admin(request)
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        account.monitoring_enabled = enabled
        record_audit(session, "admin", "account.monitor.updated", account_id=account.id)
        return {"monitoring_enabled": enabled}


@router.get("/accounts/{account_id}/session")
def download_session(account_id: uuid.UUID, request: Request):
    _require_admin(request)
    settings = get_settings()
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        string_session = decrypt_bytes(settings.encryption_key, account.session_encrypted).decode(
            "utf-8"
        )
        record_audit(session, "admin", "account.session.downloaded", account_id=account.id)
    return PlainTextResponse(
        string_session,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="slot-{account.slot_number}.session.txt"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(account_id: uuid.UUID, request: Request):
    _require_admin(request)
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        record_audit(session, "admin", "account.deleted", account_id=account.id)
        session.delete(account)
    return None


@router.post("/accounts/{account_id}/release")
def release_reserved_account(account_id: uuid.UUID, request: Request):
    _require_admin(request)
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        release_account(session, account)
        record_audit(session, "admin", "account.released", account_id=account.id)
        return {"slot_number": account.slot_number, "status": account.status.value}


@router.get("/orders")
def list_orders(request: Request):
    _require_admin(request)
    with session_scope() as session:
        orders = list(
            session.execute(select(Order).order_by(Order.created_at.desc()).limit(50)).scalars()
        )
        return {
            "orders": [
                {
                    "order_id": str(order.id),
                    "assigned_slot": order.assigned_slot,
                    "status": order.status.value,
                    "created_at": order.created_at.isoformat() if order.created_at else None,
                    "expires_at": order.expires_at.isoformat(),
                    "completed_at": order.completed_at.isoformat() if order.completed_at else None,
                }
                for order in orders
            ]
        }
