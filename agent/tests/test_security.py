"""Security signals: auth events parsed from real journal lines, files, sessions, ports."""

import json
import os
import socket
from collections import namedtuple
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sentinel_agent.runtime import StateStore
from sentinel_agent.security.auth import AuthEventCollector, parse_auth_entry
from sentinel_agent.security.state import SecurityStateCollector, watched_files

T0 = 1_765_000_000_000_000  # microseconds


def entry(identifier: str, message: str, cursor: str = "c1") -> dict[str, Any]:
    return {
        "SYSLOG_IDENTIFIER": identifier,
        "MESSAGE": message,
        "__CURSOR": cursor,
        "__REALTIME_TIMESTAMP": str(T0),
    }


@pytest.mark.parametrize(
    ("identifier", "message", "kind", "user", "ip"),
    [
        (
            "sshd",
            "Failed password for root from 203.0.113.7 port 52144 ssh2",
            "login_failed",
            "root",
            "203.0.113.7",
        ),
        (
            "sshd-session",
            "Failed password for invalid user admin from 203.0.113.9 port 40022 ssh2",
            "login_failed",
            "admin",
            "203.0.113.9",
        ),
        (
            "sshd",
            "Invalid user oracle from 2001:db8::5 port 2222",
            "invalid_user",
            "oracle",
            "2001:db8::5",
        ),
        (
            "sshd",
            "Accepted publickey for ec2-user from 198.51.100.4 port 61000 ssh2: ED25519 SHA256:abc",
            "login_succeeded",
            "ec2-user",
            "198.51.100.4",
        ),
    ],
)
def test_ssh_lines_become_events(
    identifier: str, message: str, kind: str, user: str, ip: str
) -> None:
    event = parse_auth_entry(entry(identifier, message))

    assert event is not None
    assert (event.kind, event.user, event.source_ip) == (kind, user, ip)
    assert event.occurred_at == datetime.fromtimestamp(T0 / 1_000_000, UTC)


def test_sudo_lines_keep_who_ran_what_as_whom() -> None:
    ok = parse_auth_entry(
        entry(
            "sudo",
            "    adi : TTY=pts/0 ; PWD=/home/adi ; USER=root ; "
            "COMMAND=/usr/bin/systemctl restart nginx",
        )
    )
    failed = parse_auth_entry(
        entry(
            "sudo",
            "    eve : 3 incorrect password attempts ; TTY=pts/1 ; PWD=/tmp ; "
            "USER=root ; COMMAND=/bin/bash",
        )
    )

    assert ok is not None and ok.kind == "sudo"
    assert ok.detail == {"as_user": "root", "command": "/usr/bin/systemctl restart nginx"}
    assert (
        failed is not None and failed.kind == "sudo_failed" and failed.detail == {"attempts": "3"}
    )


def test_unrelated_lines_are_ignored_not_guessed() -> None:
    assert parse_auth_entry(entry("sshd", "Server listening on 0.0.0.0 port 22.")) is None
    assert (
        parse_auth_entry(entry("sudo", "pam_unix(sudo:session): session opened for user root"))
        is None
    )
    assert (
        parse_auth_entry(entry("cron", "Failed password for root from 1.2.3.4 port 1 ssh2")) is None
    )


def test_collector_follows_its_own_cursor(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    calls: list[list[str]] = []
    lines = [
        json.dumps(entry("sshd", "Failed password for root from 203.0.113.7 port 1 ssh2", "a")),
        json.dumps(entry("sshd", "Connection closed by 203.0.113.7 port 1 [preauth]", "b")),
    ]

    def runner(argv: Any) -> str:
        calls.append(list(argv))
        return "\n".join(lines)

    collector = AuthEventCollector(
        state, runner=runner, journalctl_path="/bin/journalctl", systemd_running=lambda: True
    )
    events = collector.collect()
    lines.clear()
    collector.collect()

    assert [e.kind for e in events] == ["login_failed"]
    assert "--identifier=sshd" in calls[0] and "--identifier=sudo" in calls[0]
    assert "--after-cursor=b" in calls[1]  # cursor of the last line read, parsed or not


def test_watched_files_report_ok_missing_and_glob_matches(tmp_path: Path) -> None:
    keys = tmp_path / "home" / "adi" / ".ssh"
    keys.mkdir(parents=True)
    (keys / "authorized_keys").write_bytes(b"ssh-ed25519 AAAA adi\n")
    passwd = tmp_path / "passwd"
    passwd.write_bytes(b"root:x:0:0::/root:/bin/bash\n")  # bytes: no CRLF on Windows

    files = watched_files(
        [
            str(passwd),
            str(tmp_path / "shadow"),
            str(tmp_path / "home" / "*" / ".ssh" / "authorized_keys"),
        ]
    )

    by_path = {Path(f.path).name if "home" not in f.path else "keys": f for f in files}
    assert (
        by_path["passwd"].status == "ok"
        and by_path["passwd"].sha256
        and by_path["passwd"].size_bytes == 28
    )
    assert by_path["shadow"].status == "missing"
    assert by_path["keys"].status == "ok"


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="root can read anything")
def test_unreadable_file_is_reported_not_hidden(tmp_path: Path) -> None:
    secret = tmp_path / "shadow"
    secret.write_text("root:*:1::::::\n")
    secret.chmod(0)

    (result,) = watched_files([str(secret)])

    assert result.status == "unreadable" and result.sha256 is None


Addr = namedtuple("Addr", "ip port")


def test_sessions_and_listening_ports_from_psutil() -> None:
    fake = SimpleNamespace(
        CONN_LISTEN="LISTEN",
        NoSuchProcess=ProcessLookupError,
        AccessDenied=PermissionError,
        users=lambda: [
            SimpleNamespace(
                name="ec2-user", terminal="pts/0", host="198.51.100.4", started=1_765_000_000.0
            )
        ],
        net_connections=lambda kind: [
            SimpleNamespace(
                status="LISTEN", laddr=Addr("0.0.0.0", 443), family=socket.AF_INET, pid=10
            ),
            SimpleNamespace(
                status="LISTEN", laddr=Addr("::", 22), family=socket.AF_INET6, pid=None
            ),
            SimpleNamespace(
                status="ESTABLISHED", laddr=Addr("10.0.0.5", 51000), family=socket.AF_INET, pid=10
            ),
        ],
        Process=lambda pid: SimpleNamespace(name=lambda: "nginx"),
    )

    state = SecurityStateCollector([], ps=fake).collect()  # type: ignore[arg-type]

    assert [(s.user, s.host) for s in state.sessions] == [("ec2-user", "198.51.100.4")]
    assert [(s.protocol, s.port, s.process) for s in state.listening] == [
        ("tcp6", 22, None),
        ("tcp", 443, "nginx"),
    ]
