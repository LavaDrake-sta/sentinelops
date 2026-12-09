"""WebSocket endpoint for live dashboard updates: GET /api/v1/live (upgrade).

Event shapes:
    {"type": "server.metrics", "server_id": "..."}   new metrics arrived
    {"type": "server.logs", "server_id": "..."}      new log lines arrived
    {"type": "fleet.changed"}                         servers added/removed/status changed

Not authenticated yet: like the rest of the dashboard API it is restricted to the admin
network until Phase 8, which will require a token on connect.
"""

import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.realtime.hub import Hub

router = APIRouter(prefix="/v1", tags=["live"])

PING_INTERVAL_SECONDS = 25.0  # keeps proxies (nginx, Caddy, load balancers) from timing out


@router.websocket("/live")
async def live(websocket: WebSocket) -> None:
    hub: Hub = websocket.app.state.hub
    await websocket.accept()
    hub.add(websocket)
    try:
        while True:
            try:
                # Clients do not need to send anything; this just notices disconnects.
                await asyncio.wait_for(websocket.receive_text(), PING_INTERVAL_SECONDS)
            except TimeoutError:
                await websocket.send_text('{"type":"ping"}')
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(websocket)
        with contextlib.suppress(RuntimeError):
            await websocket.close()
