import logging
from collections.abc import Iterable
from types import ModuleType

import psutil

from sentinel_agent.schemas import DiskMetrics

logger = logging.getLogger(__name__)


class DiskCollector:
    """Usage of real, mounted filesystems. Pseudo filesystems (tmpfs, proc, overlay, ...)
    are skipped: they would trigger false "disk full" alerts."""

    name = "disks"

    def __init__(self, ignored_filesystems: Iterable[str], ps: ModuleType = psutil) -> None:
        self._ps = ps
        self._ignored = {fs.lower() for fs in ignored_filesystems}

    def collect(self) -> list[DiskMetrics]:
        disks: list[DiskMetrics] = []
        seen_mountpoints: set[str] = set()
        for part in self._ps.disk_partitions(all=False):
            fstype = (part.fstype or "").lower()
            if not fstype or fstype in self._ignored or "cdrom" in (part.opts or ""):
                continue
            if part.mountpoint in seen_mountpoints:
                continue
            try:
                usage = self._ps.disk_usage(part.mountpoint)
            except OSError:
                # e.g. an empty card reader on Windows, or a mount we may not stat
                logger.debug("disk_usage_unavailable", extra={"mountpoint": part.mountpoint})
                continue
            seen_mountpoints.add(part.mountpoint)
            disks.append(
                DiskMetrics(
                    mountpoint=part.mountpoint,
                    device=part.device,
                    fstype=part.fstype,
                    total_bytes=usage.total,
                    used_bytes=usage.used,
                    free_bytes=usage.free,
                    percent=round(usage.percent, 2),
                )
            )
        return disks
