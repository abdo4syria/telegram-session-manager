from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.security import is_admin

router = APIRouter(tags=["realtime"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    if not is_admin(websocket):
        await websocket.close(code=4401)
        return

    hub = websocket.app.state.realtime
    await hub.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(websocket)
