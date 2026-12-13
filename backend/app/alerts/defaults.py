"""Rules every new installation starts with. Editable and removable from the dashboard."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alerts import AlertRule
from app.models.enums import AlertMetric, Comparison, DetectionMethod, Severity

THRESHOLD = DetectionMethod.THRESHOLD

DEFAULT_RULES: list[dict[str, Any]] = [
    {
        "name": "Agent stopped reporting",
        "metric": AlertMetric.HEARTBEAT,
        "detection": THRESHOLD,
        "severity": Severity.CRITICAL,
        "cooldown_seconds": 0,
    },
    {
        "name": "CPU above 90% for 5 minutes",
        "metric": AlertMetric.CPU_PERCENT,
        "detection": THRESHOLD,
        "comparison": Comparison.GT,
        "threshold": 90,
        "duration_seconds": 300,
        "severity": Severity.CRITICAL,
    },
    {
        "name": "Memory above 90% for 5 minutes",
        "metric": AlertMetric.MEMORY_PERCENT,
        "detection": THRESHOLD,
        "comparison": Comparison.GT,
        "threshold": 90,
        "duration_seconds": 300,
        "severity": Severity.WARNING,
    },
    {
        "name": "Disk above 85%",
        "metric": AlertMetric.DISK_PERCENT,
        "detection": THRESHOLD,
        "comparison": Comparison.GT,
        "threshold": 85,
        "severity": Severity.WARNING,
    },
    {
        "name": "Disk above 95%",
        "metric": AlertMetric.DISK_PERCENT,
        "detection": THRESHOLD,
        "comparison": Comparison.GT,
        "threshold": 95,
        "severity": Severity.CRITICAL,
    },
    {
        "name": "Watched service is down",
        "metric": AlertMetric.SERVICE_DOWN,
        "detection": THRESHOLD,
        "duration_seconds": 30,
        "severity": Severity.CRITICAL,
    },
    {
        "name": "Watched process is not running",
        "metric": AlertMetric.PROCESS_DOWN,
        "detection": THRESHOLD,
        "duration_seconds": 30,
        "severity": Severity.WARNING,
    },
    {
        "name": "More than 20 errors in 5 minutes",
        "metric": AlertMetric.ERROR_LOG_RATE,
        "detection": THRESHOLD,
        "comparison": Comparison.GT,
        "threshold": 20,
        "duration_seconds": 300,
        "severity": Severity.WARNING,
    },
    {
        "name": "More than 10 failed logins from one address in 5 minutes",
        "description": "Brute-force attempt: the alert names the source IP.",
        "metric": AlertMetric.FAILED_LOGINS,
        "detection": THRESHOLD,
        "comparison": Comparison.GT,
        "threshold": 10,
        "duration_seconds": 300,
        "cooldown_seconds": 900,
        "severity": Severity.CRITICAL,
    },
    {
        "name": "New listening port",
        "description": "A process started listening on a port that was not open.",
        "metric": AlertMetric.NEW_LISTENING_PORT,
        "detection": THRESHOLD,
        "duration_seconds": 3600,
        "cooldown_seconds": 0,
        "severity": Severity.WARNING,
    },
    {
        "name": "Sensitive file changed",
        "description": "authorized_keys, passwd, shadow, sudoers or sshd_config.",
        "metric": AlertMetric.SENSITIVE_FILE_CHANGED,
        "detection": THRESHOLD,
        "duration_seconds": 3600,
        "cooldown_seconds": 0,
        "severity": Severity.CRITICAL,
    },
    {
        "name": "CPU unusually high for this server",
        "description": "10 minutes well above this server's own last 24 hours.",
        "metric": AlertMetric.CPU_PERCENT,
        "detection": DetectionMethod.ANOMALY,
        "comparison": Comparison.GT,
        "sensitivity": 4,
        "duration_seconds": 600,
        "severity": Severity.WARNING,
        "cooldown_seconds": 1800,
    },
    {
        "name": "Memory unusually high for this server",
        "description": "10 minutes well above this server's own last 24 hours.",
        "metric": AlertMetric.MEMORY_PERCENT,
        "detection": DetectionMethod.ANOMALY,
        "comparison": Comparison.GT,
        "sensitivity": 4,
        "duration_seconds": 600,
        "severity": Severity.WARNING,
        "cooldown_seconds": 1800,
    },
]


async def ensure_default_rules(session: AsyncSession) -> int:
    """Insert the defaults into an installation that has no rules at all.

    Only an empty table is filled: rules a user deleted on purpose never come back.
    """
    if await session.scalar(select(func.count()).select_from(AlertRule)):
        return 0
    session.add_all(AlertRule(**rule) for rule in DEFAULT_RULES)
    await session.commit()
    return len(DEFAULT_RULES)
