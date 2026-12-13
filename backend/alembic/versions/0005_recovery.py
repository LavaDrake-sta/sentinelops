"""controlled recovery: agent capabilities, one open action per target, catalog clean-up

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-13 03:30:00

- agents.recovery_capabilities: what the agent's *local* allowlist permits, as reported
  by the agent itself (agent >= 0.5). NULL = an older agent, or recovery off on the host.
- A partial unique index allows one queued-or-running action per (server, action, target):
  a double click, or two operators at once, cannot queue the same restart twice.
- restart_container leaves the catalog: no agent implements it, and offering an action
  that can never run is misleading. (Restarting containers would need membership of the
  docker group, which is root in all but name.)
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column("recovery_capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_index(
        "uq_recovery_actions_open",
        "recovery_actions",
        ["server_id", "action_type", "target"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'dispatched')"),
    )
    op.execute(
        "UPDATE recovery_action_types SET description = "
        "'Restart an allowlisted systemd unit (systemctl restart; starts it if stopped)' "
        "WHERE key = 'restart_service'"
    )
    op.execute(
        "UPDATE recovery_action_types SET description = "
        "'Read the state of an allowlisted systemd unit (read-only)' WHERE key = 'health_check'"
    )
    op.execute("DELETE FROM server_recovery_targets WHERE action_type = 'restart_container'")
    op.execute("DELETE FROM recovery_actions WHERE action_type = 'restart_container'")
    op.execute("DELETE FROM recovery_action_types WHERE key = 'restart_container'")


def downgrade() -> None:
    op.execute(
        "INSERT INTO recovery_action_types (key, description, min_role, requires_confirmation) "
        "VALUES ('restart_container', 'Restart an allowlisted Docker container', "
        "'operator', true)"
    )
    op.execute(
        "UPDATE recovery_action_types SET description = "
        "'Restart an allowlisted systemd unit (systemctl restart)' WHERE key = 'restart_service'"
    )
    op.execute(
        "UPDATE recovery_action_types SET description = "
        "'Run a predefined, read-only health check' WHERE key = 'health_check'"
    )
    op.drop_index(
        "uq_recovery_actions_open",
        table_name="recovery_actions",
        postgresql_where=sa.text("status IN ('queued', 'dispatched')"),
    )
    op.drop_column("agents", "recovery_capabilities")
