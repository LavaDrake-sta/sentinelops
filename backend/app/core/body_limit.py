"""Reject oversized request bodies before they are read into memory.

Validation such as "at most 500 snapshots" runs only after the whole body has been
parsed, so without this a single huge upload could exhaust the server's memory. Bodies
announced too large are refused at once; chunked bodies (no Content-Length) are counted
as they stream in and cut off at the limit, without buffering more than that.
"""

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import PayloadTooLargeError, error_body


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    def _error(self) -> PayloadTooLargeError:
        return PayloadTooLargeError(
            f"Request body is larger than {self.max_bytes // 1024} KiB",
            details={"max_bytes": self.max_bytes},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        for name, value in scope["headers"]:
            if name == b"content-length":
                try:
                    announced = int(value)
                except ValueError:
                    announced = 0
                if announced > self.max_bytes:
                    await _send_error(self._error(), send)
                    return
                break

        received = 0
        refused = False

        async def counting_receive() -> Message:
            nonlocal received, refused
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # Answer 413 ourselves and tell the app the client went away, so it
                    # stops reading. Whatever the app then tries to send is dropped.
                    refused = True
                    await _send_error(self._error(), send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            if not refused:
                await send(message)

        await self.app(scope, counting_receive, guarded_send)


async def _send_error(exc: PayloadTooLargeError, send: Send) -> None:
    body = json.dumps(error_body(exc.code, exc.message, exc.details)).encode()
    await send(
        {
            "type": "http.response.start",
            "status": exc.status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
