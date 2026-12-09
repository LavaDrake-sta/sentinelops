"""Stable machine identity, so the API can enforce one agent per machine.

- Linux: /etc/machine-id (systemd), generated once at install time
- Windows: HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid

A cloned VM that kept its machine-id looks like the same machine. Cloud images
regenerate it on first boot (cloud-init), so EC2 instances from one AMI differ.
"""

import re
import sys
from collections.abc import Iterable
from pathlib import Path

LINUX_PATHS = (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id"))
_VALID = re.compile(r"^[\w.-]{8,128}$")


def _read_first(paths: Iterable[Path]) -> str | None:
    for path in paths:
        try:
            value = path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            continue
        if _VALID.fullmatch(value):
            return value
    return None


def _windows_machine_guid() -> str | None:  # pragma: no cover - Windows only
    try:
        import winreg

        with winreg.OpenKey(  # type: ignore[attr-defined,unused-ignore]
            winreg.HKEY_LOCAL_MACHINE,  # type: ignore[attr-defined,unused-ignore]
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,  # type: ignore[attr-defined,unused-ignore]
        ) as key:
            value = str(winreg.QueryValueEx(key, "MachineGuid")[0])  # type: ignore[attr-defined,unused-ignore]
    except OSError:
        return None
    return value if _VALID.fullmatch(value) else None


def read_machine_id(paths: Iterable[Path] = LINUX_PATHS) -> str | None:
    if sys.platform == "win32":
        return _windows_machine_guid()
    return _read_first(paths)
