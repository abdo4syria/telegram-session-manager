from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, UTC

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.config import get_settings
from app.db import init_db, session_scope
from app.models import Account, AccountStatus
from app.realtime import RealtimeHub
from app.repository import complete_active_order_for_account, store_code_for_account
from app.routes.admin import router as admin_router
from app.routes.auth import router as auth_router
from app.routes.orders import router as orders_router
from app.routes.ws import router as ws_router
from app.sweeper import sweeper_loop
from app.telethon_manager import SessionManager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

hub = RealtimeHub()


async def handle_system_event(
    account_id: uuid.UUID, slot_number: int, kind: str, value: str
) -> None:
    settings = get_settings()
    now = datetime.now(UTC)

    with session_scope() as session:
        if kind == "code":
            order = store_code_for_account(
                session,
                account_id,
                value,
                now,
                settings.code_ttl_seconds,
            )
            if order is not None:
                await hub.broadcast(
                    {
                        "type": "code",
                        "order_id": str(order.id),
                        "slot": slot_number,
                        "code": value,
                        "twofa": order.twofa_password,
                        "expires_at": order.code_expires_at.isoformat(),
                    }
                )
        elif kind == "login_notification":
            order = complete_active_order_for_account(
                session, account_id, now, settings.completion_grace_seconds
            )
            if order is not None:
                await hub.broadcast(
                    {
                        "type": "order",
                        "order_id": str(order.id),
                        "slot": slot_number,
                        "status": order.status.value,
                    }
                )


async def _connect_stored_accounts(manager: SessionManager) -> None:
    settings = get_settings()
    with session_scope() as session:
        accounts = list(
            session.execute(
                select(Account).where(
                    Account.status.in_((AccountStatus.AVAILABLE, AccountStatus.RESERVED)),
                    Account.monitoring_enabled.is_(True),
                )
            ).scalars()
        )
        payload = [
            (account.id, account.slot_number, account.session_string) for account in accounts
        ]

    for account_id, slot_number, session_string in payload:
        try:
            await manager.start_account(account_id, slot_number, session_string)
        except Exception:
            logger.exception("فشل الاتصال بحساب مخزّن، الفتحة %s", slot_number)
            with session_scope() as session:
                account = session.get(Account, account_id)
                if account is not None:
                    account.status = AccountStatus.ERROR
                    account.last_error = "connect_failed"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    manager = SessionManager(settings.api_id, settings.api_hash, handle_system_event)
    app.state.realtime = hub
    app.state.session_manager = manager

    sweeper_task = asyncio.create_task(sweeper_loop(settings.sweeper_interval_seconds))
    await _connect_stored_accounts(manager)
    try:
        yield
    finally:
        sweeper_task.cancel()
        await manager.disconnect_all()


app = FastAPI(title="Telethon Session Manager", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://number-store.onrender.com",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(orders_router)
app.include_router(ws_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}