from __future__ import annotations

import asyncio
import logging
from datetime import datetime, UTC

from app.db import session_scope
from app.repository import expire_stale_orders, purge_expired_codes

logger = logging.getLogger(__name__)


def run_sweeper_once(now: datetime | None = None) -> dict:
    moment = now or datetime.now(UTC)
    with session_scope() as session:
        closed = expire_stale_orders(session, moment)
        purged = purge_expired_codes(session, moment)
    return {"closed_orders": closed, "purged_codes": purged}


async def sweeper_loop(interval: int) -> None:
    while True:
        try:
            await asyncio.to_thread(run_sweeper_once)
        except Exception:
            logger.exception("sweeper iteration failed")
        await asyncio.sleep(interval)
