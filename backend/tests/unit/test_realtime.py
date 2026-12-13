import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from app.main import create_app
from app.realtime.hub import Hub


class FakeSocket:
    def __init__(self, *, fail: bool = False, hang: bool = False) -> None:
        self.fail, self.hang = fail, hang
        self.messages: list[dict[str, object]] = []

    async def send_text(self, data: str) -> None:
        if self.hang:
            await asyncio.sleep(60)
        if self.fail:
            raise ConnectionResetError("gone")
        self.messages.append(json.loads(data))


async def test_publish_reaches_every_client() -> None:
    hub, a, b = Hub(), FakeSocket(), FakeSocket()
    hub.add(a)
    hub.add(b)

    await hub.publish({"type": "fleet.changed"})

    assert a.messages == b.messages == [{"type": "fleet.changed"}]


async def test_dead_or_stuck_clients_are_dropped_without_blocking_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.realtime.hub.SEND_TIMEOUT_SECONDS", 0.05)
    hub, ok, dead, stuck = Hub(), FakeSocket(), FakeSocket(fail=True), FakeSocket(hang=True)
    for socket in (ok, dead, stuck):
        hub.add(socket)

    await hub.publish({"type": "server.metrics", "server_id": "x"})

    assert ok.messages == [{"type": "server.metrics", "server_id": "x"}]
    assert hub.connections == 1


async def test_publish_without_clients_is_a_no_op() -> None:
    await Hub().publish({"type": "fleet.changed"})


def test_websocket_endpoint_registers_and_receives(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def signed_in(*_: object) -> object:
        return object()  # stands in for the User behind a valid session cookie

    monkeypatch.setattr("app.api.v1.live.websocket_user", signed_in)
    app = create_app(settings)
    with TestClient(app) as client, client.websocket_connect("/api/v1/live") as ws:
        hub: Hub = app.state.hub
        assert hub.connections == 1
        client.portal.call(hub.publish, {"type": "fleet.changed"})  # type: ignore[union-attr]
        assert ws.receive_json() == {"type": "fleet.changed"}
    assert app.state.hub.connections == 0


def test_websocket_without_a_session_is_refused(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nobody(*_: object) -> None:
        return None

    monkeypatch.setattr("app.api.v1.live.websocket_user", nobody)
    app = create_app(settings)
    with (
        TestClient(app) as client,
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect("/api/v1/live"),
    ):
        pass
    assert refused.value.code == 4401
    assert app.state.hub.connections == 0
