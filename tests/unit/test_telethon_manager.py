import asyncio
import uuid

import pytest

from app.telethon_manager import SessionInvalid, SessionManager
from tests.fixtures.session_file import make_session_string


class FakeClient:
    def __init__(self, session_string: str, api_id: int, api_hash: str) -> None:
        self.session_string = session_string
        self.handlers = []
        self.connected = False
        self.authorized = True

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def is_user_authorized(self) -> bool:
        return self.authorized

    def add_event_handler(self, callback, event) -> None:
        self.handlers.append((callback, event))

    async def get_me(self):
        return type(
            "User",
            (),
            {
                "id": 555,
                "phone": "+10000000000",
                "username": "demo",
                "first_name": "Demo",
            },
        )()


def test_start_account_registers_handler(monkeypatch, tmp_path):
    created = {}

    def factory(session_string, api_id, api_hash):
        client = FakeClient(session_string, api_id, api_hash)
        created["client"] = client
        return client

    monkeypatch.setattr("app.telethon_manager.TelegramClient", factory)

    received = []

    async def on_event(account_id, slot_number, kind, value):
        received.append((kind, value))

    manager = SessionManager(12345, "hash", on_event)
    account_id = uuid.uuid4()
    asyncio.run(manager.start_account(account_id, 1, make_session_string(tmp_path)))

    client = created["client"]
    assert client.connected is True
    assert len(client.handlers) == 1
    assert manager.is_running(account_id) is True


def test_start_account_rejects_unauthorized_session(monkeypatch, tmp_path):
    def factory(session_string, api_id, api_hash):
        client = FakeClient(session_string, api_id, api_hash)
        client.authorized = False
        return client

    monkeypatch.setattr("app.telethon_manager.TelegramClient", factory)

    async def on_event(account_id, slot_number, kind, value):
        return None

    manager = SessionManager(12345, "hash", on_event)
    with pytest.raises(SessionInvalid):
        asyncio.run(manager.start_account(uuid.uuid4(), 1, make_session_string(tmp_path)))


def test_handler_forwards_parsed_system_events(monkeypatch, tmp_path):
    created = {}

    def factory(session_string, api_id, api_hash):
        client = FakeClient(session_string, api_id, api_hash)
        created["client"] = client
        return client

    monkeypatch.setattr("app.telethon_manager.TelegramClient", factory)

    received = []

    async def on_event(account_id, slot_number, kind, value):
        received.append((kind, value))

    manager = SessionManager(12345, "hash", on_event)
    account_id = uuid.uuid4()
    asyncio.run(manager.start_account(account_id, 2, make_session_string(tmp_path)))

    handler = created["client"].handlers[0][0]
    message = type("Message", (), {"text": "Your Telegram code is: 48291"})()
    event = type("Event", (), {"message": message})()
    asyncio.run(handler(event))

    assert received == [("code", "48291")]
