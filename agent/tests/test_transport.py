"""Transport tests against a real local HTTP server (no mocking of urllib)."""

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest

from sentinel_agent.schemas import MetricsBatch
from sentinel_agent.transport import (
    MAX_RESPONSE_BYTES,
    AuthError,
    EndpointError,
    HttpSender,
    RejectedError,
    TransientError,
    parse_retry_after,
)
from tests.fakes import make_agent_info, make_snapshot


class Handler(BaseHTTPRequestHandler):
    status: ClassVar[int] = 202
    headers_to_send: ClassVar[dict[str, str]] = {}
    received: ClassVar[list[dict[str, Any]]] = []
    body: ClassVar[bytes | None] = None

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Handler.received.append(
            {
                "path": self.path,
                "headers": dict(self.headers),
                "body": json.loads(body) if body else None,
            }
        )
        payload = Handler.body or json.dumps({"error": {"code": "x", "message": "nope"}}).encode()
        self.send_response(Handler.status)
        for key, value in Handler.headers_to_send.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[str]:
    Handler.status, Handler.headers_to_send, Handler.received = 202, {}, []
    Handler.body = None
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def batch() -> MetricsBatch:
    return MetricsBatch(agent=make_agent_info(), snapshots=[make_snapshot(1), make_snapshot(2)])


def test_sends_json_with_bearer_token(server: str) -> None:
    HttpSender(server, "tok-123", timeout=2).send(batch())

    [request] = Handler.received
    assert request["path"] == "/api/agent/v1/metrics"
    assert request["headers"]["Authorization"] == "Bearer tok-123"
    assert request["headers"]["Content-Type"] == "application/json"
    assert request["headers"]["User-Agent"].startswith("sentinelops-agent/")
    assert request["body"]["schema_version"] == 1
    assert len(request["body"]["snapshots"]) == 2


@pytest.mark.parametrize(
    ("status", "error", "retry_after"),
    [
        (500, TransientError, None),
        (503, TransientError, 7.0),
        (429, TransientError, 7.0),
        (401, AuthError, None),
        (403, AuthError, None),
        (404, EndpointError, None),
        (409, AuthError, None),
        (422, RejectedError, None),
        (413, RejectedError, None),
    ],
)
def test_http_errors_are_classified(
    server: str, status: int, error: type[Exception], retry_after: float | None
) -> None:
    Handler.status = status
    Handler.headers_to_send = {"Retry-After": "7"}

    with pytest.raises(error) as excinfo:
        HttpSender(server, "tok", timeout=2).send(batch())

    assert excinfo.value.status == status  # type: ignore[attr-defined]
    if retry_after is not None:
        assert excinfo.value.retry_after == retry_after  # type: ignore[attr-defined]
    assert "x: nope" in str(excinfo.value)  # error envelope from the API is surfaced


def test_connection_refused_is_transient() -> None:
    with socket.socket() as sock:  # grab a free port, then close it: nothing listens there
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    with pytest.raises(TransientError, match="connection failed"):
        HttpSender(f"http://127.0.0.1:{port}/x", "tok", timeout=2).send(batch())


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("30", 30.0),
        ("soon", None),
        ("Wed, 21 Oct 2015 07:28:00 GMT", 0.0),
    ],
)
def test_parse_retry_after(value: str | None, expected: float | None) -> None:
    assert parse_retry_after(value) == expected


def test_logs_are_posted_to_the_logs_endpoint(server: str) -> None:
    from datetime import UTC, datetime

    from sentinel_agent.schemas import LogBatch, LogEntry

    entry = LogEntry(
        source="file",
        source_name="/var/log/app.log",
        level="error",
        message="boom",
        logged_at=datetime.now(UTC),
        dedup_key="k0000001",
    )

    HttpSender(server, "tok", timeout=2).send_logs(LogBatch(entries=[entry]))

    [request] = Handler.received
    assert request["path"] == "/api/agent/v1/logs"
    assert request["body"]["entries"][0]["message"] == "boom"


def test_an_oversized_answer_is_not_read_whole(server: str) -> None:
    Handler.body = b"x" * (MAX_RESPONSE_BYTES + 1)
    with pytest.raises(TransientError, match="larger than"):
        HttpSender(server, "tok", timeout=2).send(batch())


@pytest.mark.parametrize(
    "answer",
    [
        b"not json",
        b'{"commands": "nope"}',
        json.dumps(
            {
                "commands": [
                    {
                        "id": "a",
                        "action_type": "restart_service",
                        "target": "x" * 300,
                        "expires_at": "2030-01-01T00:00:00Z",
                    }
                ]
            }
        ).encode(),
        json.dumps(
            {
                "commands": [
                    {
                        "id": str(i),
                        "action_type": "health_check",
                        "target": "nginx",
                        "expires_at": "2030-01-01T00:00:00Z",
                    }
                    for i in range(11)
                ]
            }
        ).encode(),
    ],
)
def test_a_malformed_recovery_claim_is_a_transient_error(server: str, answer: bytes) -> None:
    """It used to raise a ValidationError that escaped tick() and ended the agent."""
    Handler.status, Handler.body = 200, answer
    with pytest.raises(TransientError, match="invalid recovery claim"):
        HttpSender(server, "tok", timeout=2).claim_recovery()


def test_unknown_fields_in_a_claim_are_ignored(server: str) -> None:
    Handler.status = 200
    Handler.body = json.dumps(
        {
            "commands": [
                {
                    "id": "a1",
                    "action_type": "restart_service",
                    "target": "nginx.service",
                    "priority": "high",
                    "expires_at": "2030-01-01T00:00:00Z",
                }
            ],
            "next_poll_s": 15,
        }
    ).encode()
    commands = HttpSender(server, "tok", timeout=2).claim_recovery()
    assert [c.target for c in commands] == ["nginx.service"]
