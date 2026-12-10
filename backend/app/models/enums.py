"""Enumerations stored in the database.

They are stored as VARCHAR + CHECK constraint, not as native PostgreSQL ENUM types:
adding a value to a native enum needs special migration handling (it cannot run inside
a transaction on older versions and can never be removed), whereas a CHECK constraint
is a plain, reversible DDL change.
"""

from enum import StrEnum


class UserRole(StrEnum):
    VIEWER = "viewer"  # read-only dashboards
    OPERATOR = "operator"  # + acknowledge alerts, run allowlisted recovery actions
    ADMIN = "admin"  # + manage servers, agents, rules and users


class Environment(StrEnum):
    PRODUCTION = "production"
    STAGING = "staging"
    DEVELOPMENT = "development"


class ServerStatus(StrEnum):
    PENDING = "pending"  # registered, agent never connected
    HEALTHY = "healthy"
    WARNING = "warning"
    CRITICAL = "critical"
    OFFLINE = "offline"  # heartbeat missing


class LogSource(StrEnum):
    JOURNALD = "journald"
    FILE = "file"
    AGENT = "agent"


class LogLevel(StrEnum):
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class AlertMetric(StrEnum):
    CPU_PERCENT = "cpu_percent"
    MEMORY_PERCENT = "memory_percent"
    DISK_PERCENT = "disk_percent"
    HEARTBEAT = "heartbeat"
    SERVICE_DOWN = "service_down"
    PROCESS_DOWN = "process_down"
    ERROR_LOG_RATE = "error_log_rate"


class Comparison(StrEnum):
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"


class DetectionMethod(StrEnum):
    THRESHOLD = "threshold"  # fixed limit, e.g. CPU > 90% for 5 minutes
    ANOMALY = "anomaly"  # deviation from this server's own normal behaviour


class Severity(StrEnum):
    WARNING = "warning"
    CRITICAL = "critical"


class AlertStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class AlertKind(StrEnum):
    RULE = "rule"  # raised by a user-defined alert rule
    SYSTEM = "system"  # raised by the platform itself, e.g. a duplicate agent


class RecoveryStatus(StrEnum):
    QUEUED = "queued"
    DISPATCHED = "dispatched"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class ActorType(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"


class IncidentStatus(StrEnum):
    PENDING_REVIEW = "pending_review"  # pinned: a person still has to look at it
    REVIEWED = "reviewed"  # someone reviewed it and wrote what happened
