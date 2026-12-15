import asyncio

from app.realtime import RealtimeHub


class FakeWebSocket:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[str] = []
        self.fail = fail

    async def accept(self) -> None:
        return None

    async def send_text(self, text: str) -> None:
        if self.fail:
            raise RuntimeError("closed")
        self.sent.append(text)


def test_broadcast_reaches_connected_clients():
    hub = RealtimeHub()
    socket = FakeWebSocket()
    asyncio.run(hub.connect(socket))
    asyncio.run(hub.broadcast({"type": "code", "value": "1"}))
    assert len(socket.sent) == 1
    assert '"type": "code"' in socket.sent[0]


def test_broadcast_drops_dead_socket():
    hub = RealtimeHub()
    good = FakeWebSocket()
    bad = FakeWebSocket(fail=True)
    asyncio.run(hub.connect(good))
    asyncio.run(hub.connect(bad))
    asyncio.run(hub.broadcast({"type": "ping"}))
    assert len(good.sent) == 1
    assert hub.connection_count == 1
