"""Time-series metrics.

One `metric_snapshots` row per agent snapshot (every 15 s per server). It is the
idempotency anchor: UNIQUE (server_id, collected_at) means a batch the agent re-sends
after a timeout is detected and skipped instead of being stored twice.

Child tables repeat server_id and collected_at (denormalized on purpose) so a chart
query - "CPU of server X over the last 24 h" - is one index range scan on
(server_id, collected_at) with no join.

High-volume tables use BIGINT identity keys: 16-byte UUIDs would only make the
indexes bigger, and these rows are never addressed individually in URLs.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

PERCENT_CHECK = "{col} >= 0 AND {col} <= 100"


def _server_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))


def _snapshot_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("metric_snapshots.id", ondelete="CASCADE"))


def _collected_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True))


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    server_id: Mapped[uuid.UUID] = _server_fk()
    collected_at: Mapped[datetime] = _collected_at()
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    uptime_seconds: Mapped[int] = mapped_column(BigInteger)
    collector_errors: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), default=list, server_default="{}"
    )
    # The heaviest processes at that moment (agent >= 0.3). JSONB, not a table: it is
    # only ever read whole, for one snapshot, when an incident is pinned.
    top_processes: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )

    __table_args__ = (
        UniqueConstraint("server_id", "collected_at", name="uq_metric_snapshots_server_time"),
        CheckConstraint("uptime_seconds >= 0", name="uptime_non_negative"),
    )


class CpuMetric(Base):
    __tablename__ = "cpu_metrics"

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("metric_snapshots.id", ondelete="CASCADE"), primary_key=True
    )
    server_id: Mapped[uuid.UUID] = _server_fk()
    collected_at: Mapped[datetime] = _collected_at()
    percent: Mapped[float] = mapped_column(Float)
    per_core: Mapped[list[float]] = mapped_column(ARRAY(REAL))
    core_count: Mapped[int] = mapped_column(Integer)
    load_1m: Mapped[float | None] = mapped_column(Float)
    load_5m: Mapped[float | None] = mapped_column(Float)
    load_15m: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (
        Index("ix_cpu_metrics_server_time", "server_id", collected_at.desc()),
        CheckConstraint(PERCENT_CHECK.format(col="percent"), name="percent_range"),
        CheckConstraint("core_count >= 1", name="core_count_positive"),
    )


class MemoryMetric(Base):
    __tablename__ = "memory_metrics"

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("metric_snapshots.id", ondelete="CASCADE"), primary_key=True
    )
    server_id: Mapped[uuid.UUID] = _server_fk()
    collected_at: Mapped[datetime] = _collected_at()
    total_bytes: Mapped[int] = mapped_column(BigInteger)
    used_bytes: Mapped[int] = mapped_column(BigInteger)
    available_bytes: Mapped[int] = mapped_column(BigInteger)
    percent: Mapped[float] = mapped_column(Float)
    swap_total_bytes: Mapped[int | None] = mapped_column(BigInteger)
    swap_used_bytes: Mapped[int | None] = mapped_column(BigInteger)
    swap_percent: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (
        Index("ix_memory_metrics_server_time", "server_id", collected_at.desc()),
        CheckConstraint(PERCENT_CHECK.format(col="percent"), name="percent_range"),
    )


class DiskMetric(Base):
    __tablename__ = "disk_metrics"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = _snapshot_fk()
    server_id: Mapped[uuid.UUID] = _server_fk()
    collected_at: Mapped[datetime] = _collected_at()
    mountpoint: Mapped[str] = mapped_column(String(512))
    device: Mapped[str] = mapped_column(String(512))
    fstype: Mapped[str] = mapped_column(String(64))
    total_bytes: Mapped[int] = mapped_column(BigInteger)
    used_bytes: Mapped[int] = mapped_column(BigInteger)
    free_bytes: Mapped[int] = mapped_column(BigInteger)
    percent: Mapped[float] = mapped_column(Float)

    __table_args__ = (
        UniqueConstraint("snapshot_id", "mountpoint", name="uq_disk_metrics_snapshot_mount"),
        Index("ix_disk_metrics_server_time", "server_id", collected_at.desc()),
        CheckConstraint(PERCENT_CHECK.format(col="percent"), name="percent_range"),
    )


class NetworkMetric(Base):
    __tablename__ = "network_metrics"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = _snapshot_fk()
    server_id: Mapped[uuid.UUID] = _server_fk()
    collected_at: Mapped[datetime] = _collected_at()
    interface: Mapped[str] = mapped_column(String(255))
    bytes_sent_per_sec: Mapped[float] = mapped_column(Float)
    bytes_recv_per_sec: Mapped[float] = mapped_column(Float)
    packets_sent_per_sec: Mapped[float] = mapped_column(Float)
    packets_recv_per_sec: Mapped[float] = mapped_column(Float)
    errors_in: Mapped[int] = mapped_column(BigInteger)
    errors_out: Mapped[int] = mapped_column(BigInteger)
    drops_in: Mapped[int] = mapped_column(BigInteger)
    drops_out: Mapped[int] = mapped_column(BigInteger)

    __table_args__ = (
        UniqueConstraint("snapshot_id", "interface", name="uq_network_metrics_snapshot_iface"),
        Index("ix_network_metrics_server_time", "server_id", collected_at.desc()),
    )


class ProcessMetric(Base):
    __tablename__ = "process_metrics"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = _snapshot_fk()
    server_id: Mapped[uuid.UUID] = _server_fk()
    collected_at: Mapped[datetime] = _collected_at()
    name: Mapped[str] = mapped_column(String(255))
    running: Mapped[bool] = mapped_column(Boolean)
    instance_count: Mapped[int] = mapped_column(Integer)
    cpu_percent: Mapped[float] = mapped_column(Float)
    memory_rss_bytes: Mapped[int] = mapped_column(BigInteger)

    __table_args__ = (
        UniqueConstraint("snapshot_id", "name", name="uq_process_metrics_snapshot_name"),
        Index("ix_process_metrics_server_time", "server_id", collected_at.desc()),
    )


class ServiceStatusMetric(Base):
    __tablename__ = "service_statuses"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = _snapshot_fk()
    server_id: Mapped[uuid.UUID] = _server_fk()
    collected_at: Mapped[datetime] = _collected_at()
    name: Mapped[str] = mapped_column(String(255))
    load_state: Mapped[str] = mapped_column(String(32))
    active_state: Mapped[str] = mapped_column(String(32))
    sub_state: Mapped[str] = mapped_column(String(32))

    __table_args__ = (
        UniqueConstraint("snapshot_id", "name", name="uq_service_statuses_snapshot_name"),
        Index("ix_service_statuses_server_time", "server_id", collected_at.desc()),
    )
