from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.functions.account import UpdatePasswordSettingsRequest

from app.code_watcher import SYSTEM_CHAT_ID, parse_system_message

logger = logging.getLogger(__name__)

SystemEventCallback = Callable[[uuid.UUID, int, str, str], Awaitable[None]]


class SessionInvalid(RuntimeError):
    """Raised when a stored session can no longer authorize a Telegram client."""


class SessionManager:
    def __init__(self, api_id: int, api_hash: str, on_event: SystemEventCallback) -> None:
        self._api_id = api_id
        self._api_hash = api_hash
        self._on_event = on_event
        self._clients: dict[uuid.UUID, TelegramClient] = {}
        self._lock = asyncio.Lock()

    def is_running(self, account_id: uuid.UUID) -> bool:
        return account_id in self._clients

    async def start_account(
        self, account_id: uuid.UUID, slot_number: int, session_string: str
    ) -> None:
        async with self._lock:
            if account_id in self._clients:
                return

            client = TelegramClient(StringSession(session_string), self._api_id, self._api_hash)
            await client.connect()
            if not await client.is_user_authorized():
                await client.disconnect()
                raise SessionInvalid("stored session is not authorized")

            async def handler(event) -> None:
                text = getattr(event.message, "text", "") or ""
                for parsed in parse_system_message(text):
                    await self._on_event(account_id, slot_number, parsed.kind, parsed.value)

            client.add_event_handler(handler, events.NewMessage(chats=[SYSTEM_CHAT_ID]))
            self._clients[account_id] = client
            logger.info("account slot %s connected", slot_number)

    async def stop_account(self, account_id: uuid.UUID) -> None:
        client = self._clients.pop(account_id, None)
        if client is not None:
            await client.disconnect()

    async def disconnect_all(self) -> None:
        for account_id in list(self._clients):
            await self.stop_account(account_id)

    async def check_account(self, account_id: uuid.UUID, session_string: str) -> dict:
        client = TelegramClient(StringSession(session_string), self._api_id, self._api_hash)
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise SessionInvalid("stored session is not authorized")
            me = await client.get_me()
            return {
                "telegram_user_id": getattr(me, "id", None),
                "phone": getattr(me, "phone", None),
                "username": getattr(me, "username", None),
                "first_name": getattr(me, "first_name", None),
            }
        finally:
            await client.disconnect()


async def remove_twofa_via_telethon(
    api_id: int, api_hash: str, session_string: str, current_password: str
) -> None:
    """إلغاء التحقق بخطوتين عن جلسة تليجرام باستخدام كلمة السر الحالية."""
    client = TelegramClient(StringSession(session_string), api_id, api_hash)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise SessionInvalid("الجلسة غير مصادق عليها")
        await client(
            UpdatePasswordSettingsRequest(
                new_password=current_password,
                new_settings=None,
            )
        )
    finally:
        await client.disconnect()
