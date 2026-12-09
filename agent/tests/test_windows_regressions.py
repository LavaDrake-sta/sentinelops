"""Regressions found on a real Windows 11 machine with a Hebrew UI and disabled
Performance Counters (psutil raises RuntimeError: "PdhAddEnglishCounterW failed")."""

import json
import os
import subprocess
import sys
from collections import namedtuple

from sentinel_agent.collectors.cpu import CpuCollector
from sentinel_agent.collectors.memory import MemoryCollector
from sentinel_agent.collectors.network import NetworkCollector, clean_interface_name
from tests.fakes import FakeClock, FakePsutil, netio

PDH_ERROR = RuntimeError("PdhAddEnglishCounterW failed. Performance counters may be disabled.")
VirtualMemory = namedtuple("VirtualMemory", "total available percent")


class NoPerfCountersPsutil(FakePsutil):
    def cpu_percent(self, interval: float | None = None, percpu: bool = False) -> list[float]:
        return [10.0, 30.0]

    def cpu_count(self) -> int:
        return 2

    def getloadavg(self) -> tuple[float, float, float]:
        raise PDH_ERROR

    def virtual_memory(self) -> VirtualMemory:
        return VirtualMemory(total=16_000, available=6_000, percent=62.5)

    def swap_memory(self) -> None:
        raise PDH_ERROR


def test_cpu_usage_survives_missing_load_average() -> None:
    cpu = CpuCollector(NoPerfCountersPsutil()).collect()  # type: ignore[arg-type]

    assert cpu.percent == 20.0
    assert cpu.per_core == [10.0, 30.0]
    assert cpu.load_1m is None


def test_memory_survives_missing_swap_counters() -> None:
    memory = MemoryCollector(NoPerfCountersPsutil()).collect()  # type: ignore[arg-type]

    assert memory.total_bytes == 16_000
    assert memory.used_bytes == 10_000
    assert memory.percent == 62.5
    assert memory.swap_total_bytes is None


def test_bidi_marks_are_stripped_from_interface_names() -> None:
    assert clean_interface_name("‏‏חיבור מקומי* 1") == "חיבור מקומי* 1"
    assert clean_interface_name("‏‏Wi-Fi") == "Wi-Fi"
    assert clean_interface_name("eth0") == "eth0"


def test_ignored_prefixes_match_after_cleaning() -> None:
    ps = FakePsutil()
    ps.net_readings = iter(
        [
            {"‏‏Wi-Fi": netio(0, 0), "‏‏Loopback Pseudo-Interface 1": netio(0, 0)},
            {"‏‏Wi-Fi": netio(10, 10), "‏‏Loopback Pseudo-Interface 1": netio(5, 5)},
        ]
    )
    clock = FakeClock()
    collector = NetworkCollector(["Loopback"], ps, clock)  # type: ignore[arg-type]
    clock.advance(1)

    assert [m.interface for m in collector.collect()] == ["Wi-Fi"]


def test_dry_run_output_is_valid_utf8_json_whatever_the_console_code_page() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "sentinel_agent", "--once"],
        capture_output=True,
        check=True,
        timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "cp1255"},
    )

    batch = json.loads(result.stdout.decode("utf-8"))
    assert batch["schema_version"] == 1
