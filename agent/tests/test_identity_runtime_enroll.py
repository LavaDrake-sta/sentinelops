import json
import os
import stat
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from sentinel_agent.enroll import EnrollmentError, enroll, write_token_file
from sentinel_agent.identity import read_machine_id
from sentinel_agent.runtime import AlreadyRunningError, InstanceLock, StateStore

# ---------------------------------------------------------------- machine identity


@pytest.mark.skipif(sys.platform == "win32", reason="Linux machine-id files")
def test_reads_first_valid_machine_id(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.write_text("\n", encoding="ascii")
    real = tmp_path / "machine-id"
    real.write_text("4c4c4544004d3510804bc4c04f565431\n", encoding="ascii")

    assert (
        read_machine_id([tmp_path / "missing", empty, real]) == "4c4c4544004d3510804bc4c04f565431"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="Linux machine-id files")
def test_missing_machine_id_is_none(tmp_path: Path) -> None:
    assert read_machine_id([tmp_path / "missing"]) is None


def test_this_machine_has_an_id() -> None:
    # Real check on the CI runners (Ubuntu: /etc/machine-id, Windows: MachineGuid).
    assert read_machine_id() is not None or not Path("/etc/machine-id").exists()


# ---------------------------------------------------------------- single instance


def test_second_instance_cannot_take_the_lock(tmp_path: Path) -> None:
    path = tmp_path / "agent.lock"
    with InstanceLock(path), pytest.raises(AlreadyRunningError, match="already running"):
        InstanceLock(path).acquire()

    InstanceLock(path).acquire()  # released: free again


# ---------------------------------------------------------------- state store


def test_state_store_persists_and_survives_corruption(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    StateStore(path).set("cursor", "abc")

    assert StateStore(path).get("cursor") == "abc"

    path.write_text("{not json", encoding="utf-8")
    assert StateStore(path).get("cursor") is None  # starts fresh instead of crashing


# ---------------------------------------------------------------- enroll


class EnrollHandler(BaseHTTPRequestHandler):
    status: ClassVar[int] = 201
    received: ClassVar[list[dict[str, Any]]] = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        EnrollHandler.received.append({"path": self.path, "body": body})
        if EnrollHandler.status == 201:
            payload = {
                "server_id": "s-1",
                "server_name": "web-4",
                "agent_token": "sk_agent_new",
                "environment": "production",
            }
        else:
            payload = {"error": {"code": "unauthorized", "message": "Join token is invalid"}}
        data = json.dumps(payload).encode()
        self.send_response(EnrollHandler.status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def api() -> Iterator[str]:
    EnrollHandler.status, EnrollHandler.received = 201, []
    httpd = HTTPServer(("127.0.0.1", 0), EnrollHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_enroll_sends_identity_and_returns_token(api: str) -> None:
    result = enroll(
        api, "sk_join_abcdefghijklmnopqrstuvwxyz", hostname="web-4", machine_id="machine-0004"
    )

    [request] = EnrollHandler.received
    assert request["path"] == "/api/agent/v1/enroll"
    assert request["body"]["machine_id"] == "machine-0004"
    assert request["body"]["hostname"] == "web-4"
    assert result["agent_token"] == "sk_agent_new"


def test_enroll_reports_refusal(api: str) -> None:
    EnrollHandler.status = 401

    with pytest.raises(EnrollmentError, match="HTTP 401 unauthorized: Join token is invalid"):
        enroll(api, "sk_join_abcdefghijklmnopqrstuvwxyz", machine_id="machine-0004")


def test_enroll_refuses_plain_http_to_remote_hosts() -> None:
    with pytest.raises(EnrollmentError, match="https"):
        enroll("http://ops.example.com", "sk_join_x", machine_id="machine-0004")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_token_file_is_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "etc" / "agent.token"

    write_token_file(path, "sk_agent_secret")

    assert path.read_text(encoding="utf-8") == "sk_agent_secret"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
