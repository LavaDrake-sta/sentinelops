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
    # Host security (Phase 7b): evaluated from security events, not from samples.
    FAILED_LOGINS = "failed_logins"
    NEW_LISTENING_PORT = "new_listening_port"
    SENSITIVE_FILE_CHANGED = "sensitive_file_changed"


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


class SecurityEventKind(StrEnum):
    # From the system journal (sent by the agent)
    LOGIN_FAILED = "login_failed"
    INVALID_USER = "invalid_user"
    LOGIN_SUCCEEDED = "login_succeeded"
    SUDO = "sudo"
    SUDO_FAILED = "sudo_failed"
    # Derived on the server by comparing consecutive security states
    SESSION_OPENED = "session_opened"
    SESSION_CLOSED = "session_closed"
    PORT_OPENED = "port_opened"
    PORT_CLOSED = "port_closed"
    FILE_CHANGED = "file_changed"
    FILE_CREATED = "file_created"
    FILE_REMOVED = "file_removed"
