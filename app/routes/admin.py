from __future__ import annotations

import json
import uuid
from datetime import datetime, UTC

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, text

from app.bundle import AccountBundle, InvalidBundle, parse_bundle
from app.config import get_settings

from app.db import session_scope
from app.models import Account, AccountStatus, Order, Product, User
from app.repository import record_audit, release_account, remove_twofa
from app.security import is_admin
from app.session_tools import InvalidSessionFile, session_file_to_string
from app.telethon_manager import remove_twofa_via_telethon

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
        products = list(
            session.execute(select(Product).order_by(Product.name)).scalars()
        )

        codes = {
            account.id: {"code": account.last_code, "expired": False, "twofa": account.twofa_password}
            for account in accounts
        }

        context = {
            "accounts": accounts,
            "orders": orders,
            "products": products,
            "codes": codes,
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

    # إلغاء التحقق بخطوتين عن كل حساب عبر تيليثون قبل الرفع إلى قاعدة البيانات
    cleared: list[tuple[AccountBundle, str]] = []
    for bundle, string_session in prepared:
        try:
            await remove_twofa_via_telethon(
                settings.api_id, settings.api_hash, string_session, bundle.twofa_password
            )
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"فشل إلغاء التحقق بخطوتين عن {bundle.phone}: {exc}",
            ) from exc
        cleared.append((bundle, string_session))

    created = []
    with session_scope() as session:
        used = {row for row in session.execute(select(Account.slot_number)).scalars()}
        free_slots = [n for n in range(1, settings.stock_size + 1) if n not in used]
        if len(cleared) > len(free_slots):
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "bundle_exceeds_stock",
                    "message": "ZIP contains more accounts than available stock slots",
                    "bundle_count": len(cleared),
                    "available_slots": len(free_slots),
                    "stock_size": settings.stock_size,
                },
            )

        for bundle, string_session in cleared:
            slot = free_slots[0]
            free_slots.pop(0)
            account = Account(
                id=uuid.uuid4(),
                slot_number=slot,
                label=label or bundle.phone,
                phone=bundle.phone,
                session_string=string_session,
                twofa_password=None,
                twofa_pending=None,
                twofa_enabled=False,
                monitoring_enabled=False,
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
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        manager = getattr(request.app.state, "session_manager", None)
        if manager is None:
            raise HTTPException(status_code=503, detail="telethon manager not started")
        try:
            info = await manager.check_account(account.id, account.session_string)
        except Exception as exc:
            account.status = AccountStatus.INVALID
            account.last_error = type(exc).__name__
            account.last_checked_at = datetime.now(UTC)
            raise HTTPException(status_code=409, detail="session is not valid") from exc
        account.telegram_user_id = info["telegram_user_id"]
        account.phone = info["phone"]
        account.username = info["username"]
        account.status = AccountStatus.AVAILABLE
        account.monitoring_enabled = True
        account.last_error = None
        account.last_checked_at = datetime.now(UTC)

        # تشغيل الحساب في مدير الجلسات ليبقى متصلاً ويستقبل أكواد التحقق من تليجرام
        try:
            await manager.start_account(account.id, account.slot_number, account.session_string)
        except Exception as exc:
            account.status = AccountStatus.ERROR
            account.last_error = "connect_failed"
            account.last_checked_at = datetime.now(UTC)
            raise HTTPException(status_code=409, detail="فشل تشغيل الحساب للمراقبة") from exc

        record_audit(session, "admin", "account.check.monitor.enabled", account_id=account.id)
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
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        string_session = account.session_string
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


@router.post("/accounts/{account_id}/remove-twofa")
def remove_twofa_account(account_id: uuid.UUID, request: Request):
    _require_admin(request)
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        remove_twofa(session, account)
        record_audit(session, "admin", "account.twofa.removed", account_id=account.id)
        return {"slot_number": account.slot_number, "twofa_enabled": False}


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
                    "code": order.code,
                    "twofa_password": order.twofa_password,
                    "created_at": order.created_at.isoformat() if order.created_at else None,
                    "expires_at": order.expires_at.isoformat(),
                    "completed_at": order.completed_at.isoformat() if order.completed_at else None,
                }
                for order in orders
            ]
        }


@router.get("/products")
def list_products(request: Request):
    _require_admin(request)
    with session_scope() as session:
        products = list(
            session.execute(select(Product).order_by(Product.name)).scalars()
        )
        return {
            "products": [
                {
                    "id": str(product.id),
                    "name": product.name,
                    "stock_size": product.stock_size,
                    "active": product.active,
                }
                for product in products
            ]
        }


@router.get("/users")
def list_users(request: Request):
    _require_admin(request)
    with session_scope() as session:
        users = list(
            session.execute(select(User).order_by(User.created_at.desc())).scalars()
        )
        return {
            "users": [
                {
                    "id": str(user.id),
                    "name": user.name,
                    "balance": user.balance,
                    "created_at": user.created_at.isoformat() if user.created_at else None,
                }
                for user in users
            ]
        }


@router.post("/users")
def create_user(request: Request, name: str = Form(...), balance: int = Form(default=0)):
    _require_admin(request)
    with session_scope() as session:
        user = User(id=uuid.uuid4(), name=name, balance=balance)
        session.add(user)
        session.flush()
        record_audit(session, "admin", "user.created", details=name)
        return {
            "id": str(user.id),
            "name": user.name,
            "balance": user.balance,
        }


@router.post("/users/{user_id}/topup")
def topup_user(user_id: uuid.UUID, request: Request, amount: int = Form(...)):
    _require_admin(request)
    with session_scope() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="user not found")
        user.balance += amount
        session.flush()
        record_audit(session, "admin", "user.topup", account_id=user_id, details=str(amount))
        return {
            "id": str(user.id),
            "name": user.name,
            "balance": user.balance,
        }


@router.post("/products")
def create_product(request: Request, name: str = Form(...), stock_size: int = Form(default=5)):
    _require_admin(request)
    with session_scope() as session:
        product = Product(
            name=name,
            stock_size=stock_size,
            active=True,
        )
        session.add(product)
        session.flush()
        record_audit(session, "admin", "product.created", details=name)
        return {
            "id": str(product.id),
            "name": product.name,
            "stock_size": product.stock_size,
            "active": product.active,
        }


@router.post("/products/{product_id}/toggle")
def toggle_product(product_id: uuid.UUID, request: Request):
    _require_admin(request)
    with session_scope() as session:
        product = session.get(Product, product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="product not found")
        product.active = not product.active
        record_audit(session, "admin", "product.toggled", details=product.name)
        return {"id": str(product.id), "active": product.active}


@router.delete("/products/{product_id}", status_code=204)
def delete_product(product_id: uuid.UUID, request: Request):
    _require_admin(request)
    with session_scope() as session:
        product = session.get(Product, product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="product not found")
        record_audit(session, "admin", "product.deleted", details=product.name)
        session.delete(product)
    return None


@router.post("/database/clear")
def clear_database(request: Request):
    """مسح جميع السجلات من كل الجداول (إجراء مدمر لا يمكن التراجع عنه)."""
    _require_admin(request)
    with session_scope() as session:
        # ترتيب الحذف يراعي قيود المفاتيح الخارجية
        session.execute(text("DELETE FROM audit_logs"))
        session.execute(text("DELETE FROM orders"))
        session.execute(text("DELETE FROM accounts"))
        session.execute(text("DELETE FROM users"))
        session.execute(text("DELETE FROM products"))
        session.flush()
    return {"status": "cleared"}