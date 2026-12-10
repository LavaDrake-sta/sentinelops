import os
from collections.abc import Sequence

import psutil
import pytest

from sentinel_agent.collectors.disk import DiskCollector
from sentinel_agent.collectors.network import NetworkCollector
from sentinel_agent.collectors.processes import ProcessCollector
from sentinel_agent.collectors.services import ServiceCollector, parse_systemctl_show
from tests.fakes import FakeClock, FakePsutil, Partition, Usage, netio

# ---------------------------------------------------------------- network


def test_network_reports_rates_per_second() -> None:
    ps = FakePsutil()
    ps.net_readings = iter(
        [
            {"eth0": netio(1_000, 5_000)},
            {"eth0": netio(31_000, 65_000, errin=3)},
        ]
    )
    clock = FakeClock()
    collector = NetworkCollector(["lo"], ps, clock)  # type: ignore[arg-type]

    clock.advance(15)
    [eth0] = collector.collect()

    assert eth0.interface == "eth0"
    assert eth0.bytes_sent_per_sec == 2_000.0  # 30 000 bytes / 15 s
    assert eth0.bytes_recv_per_sec == 4_000.0
    assert eth0.errors_in == 3


def test_network_counter_reset_reports_zero_not_negative() -> None:
    ps = FakePsutil()
    ps.net_readings = iter([{"eth0": netio(90_000, 90_000)}, {"eth0": netio(10, 10)}])
    clock = FakeClock()
    collector = NetworkCollector([], ps, clock)  # type: ignore[arg-type]

    clock.advance(10)
    [eth0] = collector.collect()

    assert eth0.bytes_sent_per_sec == 0.0


def test_network_skips_ignored_and_brand_new_interfaces() -> None:
    ps = FakePsutil()
    ps.net_readings = iter(
        [
            {"eth0": netio(0, 0), "lo": netio(0, 0)},
            {
                "eth0": netio(10, 10),
                "lo": netio(10, 10),
                "veth9a": netio(1, 1),
                "wlan0": netio(5, 5),
            },
        ]
    )
    clock = FakeClock()
    collector = NetworkCollector(["lo", "veth"], ps, clock)  # type: ignore[arg-type]

    clock.advance(1)

    assert [m.interface for m in collector.collect()] == ["eth0"]  # wlan0 appears next cycle


# ---------------------------------------------------------------- disk


def test_disk_skips_pseudo_filesystems_and_unreadable_mounts() -> None:
    ps = FakePsutil()
    ps.partitions = [
        Partition("/dev/sda1", "/", "ext4", "rw"),
        Partition("tmpfs", "/run", "tmpfs", "rw"),
        Partition("/dev/sdb1", "/data", "xfs", "rw"),
        Partition("/dev/sr0", "/media/cd", "iso9660", "ro,cdrom"),
        Partition("D:\\", "D:\\", "NTFS", "rw"),
    ]
    ps.usages = {
        "/": Usage(100, 40, 60, 40.0),
        "/data": Usage(200, 190, 10, 95.0),
        "D:\\": PermissionError("device not ready"),
    }

    disks = DiskCollector(["tmpfs"], ps).collect()  # type: ignore[arg-type]

    assert [(d.mountpoint, d.percent) for d in disks] == [("/", 40.0), ("/data", 95.0)]


# ---------------------------------------------------------------- processes (real psutil)


def test_process_collector_finds_running_and_missing_processes() -> None:
    own_name = psutil.Process(os.getpid()).name()
    collector = ProcessCollector([own_name, "definitely-not-running-xyz"])

    by_name = {p.name: p for p in collector.collect()}

    assert by_name[own_name].running is True
    assert by_name[own_name].instance_count >= 1
    assert by_name[own_name].memory_rss_bytes > 0
    assert by_name["definitely-not-running-xyz"].running is False
    assert by_name["definitely-not-running-xyz"].instance_count == 0


def test_process_names_match_case_insensitively_without_exe_suffix() -> None:
    own_name = psutil.Process(os.getpid()).name()
    alias = own_name.upper().removesuffix(".EXE")

    [result] = ProcessCollector([alias]).collect()

    assert result.running is True
    assert result.name == alias  # reported under the configured name


# ---------------------------------------------------------------- services

SYSTEMCTL_OUTPUT = """Id=nginx.service
LoadState=loaded
ActiveState=active
SubState=running

Id=postgresql.service
LoadState=loaded
ActiveState=failed
SubState=failed

Id=missing.service
LoadState=not-found
ActiveState=inactive
SubState=dead
"""


def test_parse_systemctl_show_maps_each_unit() -> None:
    units = ["nginx.service", "postgresql.service", "missing.service", "absent.service"]

    statuses = {s.name: s for s in parse_systemctl_show(SYSTEMCTL_OUTPUT, units)}

    assert statuses["nginx.service"].active_state == "active"
    assert statuses["postgresql.service"].sub_state == "failed"
    assert statuses["missing.service"].load_state == "not-found"
    assert statuses["absent.service"].active_state == "unknown"


def test_service_collector_uses_fixed_argv_with_end_of_options_marker() -> None:
    calls: list[Sequence[str]] = []

    def runner(argv: Sequence[str]) -> str:
        calls.append(argv)
        return SYSTEMCTL_OUTPUT

    collector = ServiceCollector(
        ["nginx.service"], runner, systemctl_path="/usr/bin/systemctl", systemd_running=lambda: True
    )
    [status] = collector.collect()

    assert status.active_state == "active"
    assert calls == [
        [
            "/usr/bin/systemctl",
            "show",
            "--property=Id,LoadState,ActiveState,SubState",
            "--",
            "nginx.service",
        ]
    ]


@pytest.mark.parametrize(("path", "running"), [(None, True), ("/usr/bin/systemctl", False)])
def test_service_collector_is_a_no_op_without_systemd(path: str | None, running: bool) -> None:
    def runner(argv: Sequence[str]) -> str:
        raise AssertionError("must not run systemctl")

    collector = ServiceCollector(
        ["nginx.service"], runner, systemctl_path=path, systemd_running=lambda: running
    )
    if path is None:
        collector._systemctl = None  # simulate "systemctl not installed"
        collector._supported = False

    assert collector.collect() == []
    assert collector.supported is False


def test_top_processes_reports_heavy_processes_without_command_lines() -> None:
    import os

    from sentinel_agent.collectors.top_processes import TopProcessCollector

    collector = TopProcessCollector(limit=1000)  # large: this test process must be included
    collector.collect()  # first call primes cpu_percent
    rows = collector.collect()

    me = next(r for r in rows if r.pid == os.getpid())
    assert me.memory_rss_bytes > 0
    assert 0 <= me.cpu_percent <= 100
    assert "cmdline" not in me.model_dump()


def test_top_processes_is_the_union_of_top_cpu_and_top_memory() -> None:
    from sentinel_agent.collectors.top_processes import TopProcessCollector

    rows = TopProcessCollector(limit=3).collect()

    assert 1 <= len(rows) <= 6
    assert TopProcessCollector(limit=0).collect() == []
