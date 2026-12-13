"""ORM models.

Every model module must be imported here so `Base.metadata` sees it; Alembic's
env.py imports this package before autogenerating migrations.
"""

from app.models.alerts import Alert, AlertRule
from app.models.audit import AuditLog
from app.models.incidents import Incident
from app.models.logs import LogEntry
from app.models.metrics import (
    CpuMetric,
    DiskMetric,
    MemoryMetric,
    MetricSnapshot,
    NetworkMetric,
    ProcessMetric,
    ServiceStatusMetric,
)
from app.models.recovery import RecoveryAction, RecoveryActionType, ServerRecoveryTarget
from app.models.security import SecurityEvent, ServerSecurityState
from app.models.server import Agent, EnrollmentToken, Server, ServerGroup
from app.models.user import User, UserSession

__all__ = [
    "Agent",
    "Alert",
    "AlertRule",
    "AuditLog",
    "CpuMetric",
    "DiskMetric",
    "EnrollmentToken",
    "Incident",
    "LogEntry",
    "MemoryMetric",
    "MetricSnapshot",
    "NetworkMetric",
    "ProcessMetric",
    "RecoveryAction",
    "RecoveryActionType",
    "SecurityEvent",
    "Server",
    "ServerGroup",
    "ServerRecoveryTarget",
    "ServerSecurityState",
    "ServiceStatusMetric",
    "User",
    "UserSession",
]
