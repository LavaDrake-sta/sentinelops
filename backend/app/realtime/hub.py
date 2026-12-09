"""In-process WebSocket fan-out for live dashboard updates.

Events are small notifications ("server X has new metrics"), not the data itself: the
dashboard re-fetches what it shows. That keeps one source of truth (the REST API) and
makes a missed event harmless - the next one, or the next poll, catches up.

Single process only. With several API replicas, publish through Redis pub/sub (or
PostgreSQL LISTEN/NOTIFY) instead; the publish() call sites stay the same.
"""

import asyncio
import contextlib
import json
import logging
from typing import Any, Protocol

logger = logging.getLogger(__name__)

SEND_TIMEOUT_SECONDS = 2.0


class Socket(Protocol):
    async def send_text(self, data: str) -> None: ...


class Hub:
    def __init__(self) -> None:
        self._sockets: set[Socket] = set()

    @property
    def connections(self) -> int:
        return len(self._sockets)

    def add(self, socket: Socket) -> None:
        self._sockets.add(socket)

    def remove(self, socket: Socket) -> None:
        self._sockets.discard(socket)

    async def publish(self, event: dict[str, Any]) -> None:
        """Send to every client; a slow or dead client is dropped, never blocks the rest."""
        if not self._sockets:
            return
        message = json.dumps(event, default=str)
        sockets = list(self._sockets)
        results = await asyncio.gather(
            *(asyncio.wait_for(s.send_text(message), SEND_TIMEOUT_SECONDS) for s in sockets),
            return_exceptions=True,
        )
        for socket, result in zip(sockets, results, strict=True):
            if isinstance(result, BaseException):
                self._sockets.discard(socket)
                logger.info("websocket_dropped", extra={"reason": type(result).__name__})

    async def close_all(self) -> None:
        for socket in list(self._sockets):
            close = getattr(socket, "close", None)
            if close is not None:
                with contextlib.suppress(Exception):
                    await close()
        self._sockets.clear()
