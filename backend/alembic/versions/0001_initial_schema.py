"""Initial schema: servers, groups, agents, metrics, logs, alerts, recovery, audit.

Beyond what autogenerate produces, this migration adds:
- an append-only trigger on audit_logs (UPDATE/DELETE are rejected)
- the seed catalog of recovery action types

Revision ID: 0001
Revises:
Create Date: 2026-12-09 14:17:54.070036
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recovery_action_types",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "min_role",
            sa.Enum(
                "viewer",
                "operator",
                "admin",
                name="user_role",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "requires_confirmation", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_recovery_action_types")),
    )
    op.create_table(
        "server_groups",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("min_healthy_servers", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "min_healthy_servers IS NULL OR min_healthy_servers >= 1",
            name=op.f("ck_server_groups_min_healthy"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_server_groups")),
        sa.UniqueConstraint("name", name=op.f("uq_server_groups_name")),
    )
    op.create_table(
        "users",
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "viewer",
                "operator",
                "admin",
                name="user_role",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="viewer",
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(
        "uq_users_email_lower", "users", [sa.literal_column("lower(email)")], unique=True
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "actor_type",
            sa.Enum(
                "user",
                "agent",
                "system",
                name="actor_type",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("actor_label", sa.String(length=320), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=50), nullable=True),
        sa.Column("resource_id", sa.String(length=100), nullable=True),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_audit_logs_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(
        "ix_audit_logs_actor",
        "audit_logs",
        ["actor_user_id", sa.literal_column("occurred_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_audit_logs_occurred",
        "audit_logs",
        [sa.literal_column("occurred_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_audit_logs_resource", "audit_logs", ["resource_type", "resource_id"], unique=False
    )
    op.create_table(
        "enrollment_tokens",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_prefix", sa.String(length=16), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column(
            "environment",
            sa.Enum(
                "production",
                "staging",
                "development",
                name="environment",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="production",
            nullable=False,
        ),
        sa.Column(
            "labels",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("use_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "max_uses IS NULL OR max_uses >= 1", name=op.f("ck_enrollment_tokens_max_uses_positive")
        ),
        sa.CheckConstraint(
            "max_uses IS NULL OR use_count <= max_uses",
            name=op.f("ck_enrollment_tokens_use_count_within_limit"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_enrollment_tokens_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["server_groups.id"],
            name=op.f("fk_enrollment_tokens_group_id_server_groups"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_enrollment_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_enrollment_tokens_token_hash")),
    )
    op.create_table(
        "servers",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column(
            "environment",
            sa.Enum(
                "production",
                "staging",
                "development",
                name="environment",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="production",
            nullable=False,
        ),
        sa.Column(
            "labels",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "healthy",
                "warning",
                "critical",
                "offline",
                name="server_status",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "recovery_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["server_groups.id"],
            name=op.f("fk_servers_group_id_server_groups"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_servers")),
        sa.UniqueConstraint("name", name=op.f("uq_servers_name")),
    )
    op.create_index(op.f("ix_servers_group_id"), "servers", ["group_id"], unique=False)
    op.create_index(
        "ix_servers_labels", "servers", ["labels"], unique=False, postgresql_using="gin"
    )
    op.create_index("ix_servers_status", "servers", ["status"], unique=False)
    op.create_table(
        "agents",
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_prefix", sa.String(length=16), nullable=False),
        sa.Column("machine_id", sa.String(length=128), nullable=True),
        sa.Column("hostname", sa.String(length=255), nullable=True),
        sa.Column("agent_version", sa.String(length=32), nullable=True),
        sa.Column("platform", sa.String(length=64), nullable=True),
        sa.Column("platform_release", sa.String(length=128), nullable=True),
        sa.Column("boot_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ip", postgresql.INET(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_agents_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agents")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_agents_token_hash")),
    )
    op.create_index("ix_agents_last_seen_at", "agents", ["last_seen_at"], unique=False)
    op.create_index(
        "uq_agents_active_machine",
        "agents",
        ["machine_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL AND machine_id IS NOT NULL"),
    )
    op.create_index(
        "uq_agents_active_server",
        "agents",
        ["server_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_table(
        "alert_rules",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "metric",
            sa.Enum(
                "cpu_percent",
                "memory_percent",
                "disk_percent",
                "heartbeat",
                "service_down",
                "process_down",
                "error_log_rate",
                name="alert_metric",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "detection",
            sa.Enum(
                "threshold",
                "anomaly",
                name="detection_method",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="threshold",
            nullable=False,
        ),
        sa.Column(
            "comparison",
            sa.Enum(
                "gt",
                "gte",
                "lt",
                "lte",
                name="comparison",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("sensitivity", sa.Float(), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "severity",
            sa.Enum(
                "warning", "critical", name="severity", native_enum=False, create_constraint=True
            ),
            nullable=False,
        ),
        sa.Column("cooldown_seconds", sa.Integer(), server_default=sa.text("300"), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=True),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column("resource_filter", sa.String(length=512), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "detection <> 'anomaly' OR (sensitivity IS NOT NULL AND sensitivity > 0)",
            name=op.f("ck_alert_rules_anomaly_rule_complete"),
        ),
        sa.CheckConstraint(
            "detection <> 'threshold' OR metric IN ('heartbeat', 'service_down', 'process_down') OR (threshold IS NOT NULL AND comparison IS NOT NULL)",
            name=op.f("ck_alert_rules_threshold_rule_complete"),
        ),
        sa.CheckConstraint(
            "NOT (server_id IS NOT NULL AND group_id IS NOT NULL)",
            name=op.f("ck_alert_rules_single_scope"),
        ),
        sa.CheckConstraint(
            "cooldown_seconds >= 0", name=op.f("ck_alert_rules_cooldown_non_negative")
        ),
        sa.CheckConstraint(
            "duration_seconds >= 0", name=op.f("ck_alert_rules_duration_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_alert_rules_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["server_groups.id"],
            name=op.f("fk_alert_rules_group_id_server_groups"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_alert_rules_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_rules")),
    )
    op.create_index(op.f("ix_alert_rules_group_id"), "alert_rules", ["group_id"], unique=False)
    op.create_index(op.f("ix_alert_rules_server_id"), "alert_rules", ["server_id"], unique=False)
    op.create_table(
        "log_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column(
            "source",
            sa.Enum(
                "journald",
                "file",
                "agent",
                name="log_source",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("source_name", sa.String(length=512), nullable=False),
        sa.Column(
            "level",
            sa.Enum(
                "warning",
                "error",
                "critical",
                name="log_level",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("logged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("dedup_key", sa.String(length=128), nullable=False),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_log_entries_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_log_entries")),
    )
    op.create_index(
        "ix_log_entries_message_fts",
        "log_entries",
        [sa.literal_column("to_tsvector('simple', message)")],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_log_entries_server_level_time",
        "log_entries",
        ["server_id", "level", sa.literal_column("logged_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_log_entries_server_time",
        "log_entries",
        ["server_id", sa.literal_column("logged_at DESC")],
        unique=False,
    )
    op.create_index(
        "uq_log_entries_server_dedup", "log_entries", ["server_id", "dedup_key"], unique=True
    )
    op.create_table(
        "metric_snapshots",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("uptime_seconds", sa.BigInteger(), nullable=False),
        sa.Column(
            "collector_errors",
            postgresql.ARRAY(sa.String(length=32)),
            server_default="{}",
            nullable=False,
        ),
        sa.CheckConstraint(
            "uptime_seconds >= 0", name=op.f("ck_metric_snapshots_uptime_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_metric_snapshots_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_metric_snapshots")),
        sa.UniqueConstraint("server_id", "collected_at", name="uq_metric_snapshots_server_time"),
    )
    op.create_table(
        "server_recovery_targets",
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["action_type"],
            ["recovery_action_types.key"],
            name=op.f("fk_server_recovery_targets_action_type_recovery_action_types"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_server_recovery_targets_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "server_id", "action_type", "target", name=op.f("pk_server_recovery_targets")
        ),
    )
    op.create_table(
        "alerts",
        sa.Column(
            "kind",
            sa.Enum("rule", "system", name="alert_kind", native_enum=False, create_constraint=True),
            server_default="rule",
            nullable=False,
        ),
        sa.Column("rule_id", sa.Uuid(), nullable=True),
        sa.Column("server_id", sa.Uuid(), nullable=True),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column("resource_key", sa.String(length=512), server_default="", nullable=False),
        sa.Column("dedup_key", sa.String(length=700), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "open",
                "acknowledged",
                "resolved",
                name="alert_status",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="open",
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.Enum(
                "warning", "critical", name="severity", native_enum=False, create_constraint=True
            ),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("trigger_value", sa.Float(), nullable=True),
        sa.Column(
            "opened_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "kind <> 'rule' OR rule_id IS NOT NULL OR status = 'resolved'",
            name=op.f("ck_alerts_rule_alert_has_rule"),
        ),
        sa.CheckConstraint(
            "status <> 'resolved' OR resolved_at IS NOT NULL",
            name=op.f("ck_alerts_resolved_has_timestamp"),
        ),
        sa.CheckConstraint(
            "status = 'open' OR acknowledged_at IS NOT NULL OR resolved_at IS NOT NULL",
            name=op.f("ck_alerts_lifecycle_timestamps"),
        ),
        sa.ForeignKeyConstraint(
            ["acknowledged_by_id"],
            ["users.id"],
            name=op.f("fk_alerts_acknowledged_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["server_groups.id"],
            name=op.f("fk_alerts_group_id_server_groups"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_id"],
            ["users.id"],
            name=op.f("fk_alerts_resolved_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["rule_id"],
            ["alert_rules.id"],
            name=op.f("fk_alerts_rule_id_alert_rules"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_alerts_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts")),
    )
    op.create_index(
        "ix_alerts_server_opened",
        "alerts",
        ["server_id", sa.literal_column("opened_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_alerts_status_opened",
        "alerts",
        ["status", sa.literal_column("opened_at DESC")],
        unique=False,
    )
    op.create_index(
        "uq_alerts_active_dedup",
        "alerts",
        ["dedup_key"],
        unique=True,
        postgresql_where=sa.text("status <> 'resolved'"),
    )
    op.create_table(
        "cpu_metrics",
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("percent", sa.Float(), nullable=False),
        sa.Column("per_core", postgresql.ARRAY(sa.REAL()), nullable=False),
        sa.Column("core_count", sa.Integer(), nullable=False),
        sa.Column("load_1m", sa.Float(), nullable=True),
        sa.Column("load_5m", sa.Float(), nullable=True),
        sa.Column("load_15m", sa.Float(), nullable=True),
        sa.CheckConstraint("core_count >= 1", name=op.f("ck_cpu_metrics_core_count_positive")),
        sa.CheckConstraint(
            "percent >= 0 AND percent <= 100", name=op.f("ck_cpu_metrics_percent_range")
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_cpu_metrics_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["metric_snapshots.id"],
            name=op.f("fk_cpu_metrics_snapshot_id_metric_snapshots"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("snapshot_id", name=op.f("pk_cpu_metrics")),
    )
    op.create_index(
        "ix_cpu_metrics_server_time",
        "cpu_metrics",
        ["server_id", sa.literal_column("collected_at DESC")],
        unique=False,
    )
    op.create_table(
        "disk_metrics",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mountpoint", sa.String(length=512), nullable=False),
        sa.Column("device", sa.String(length=512), nullable=False),
        sa.Column("fstype", sa.String(length=64), nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), nullable=False),
        sa.Column("used_bytes", sa.BigInteger(), nullable=False),
        sa.Column("free_bytes", sa.BigInteger(), nullable=False),
        sa.Column("percent", sa.Float(), nullable=False),
        sa.CheckConstraint(
            "percent >= 0 AND percent <= 100", name=op.f("ck_disk_metrics_percent_range")
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_disk_metrics_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["metric_snapshots.id"],
            name=op.f("fk_disk_metrics_snapshot_id_metric_snapshots"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_disk_metrics")),
        sa.UniqueConstraint("snapshot_id", "mountpoint", name="uq_disk_metrics_snapshot_mount"),
    )
    op.create_index(
        "ix_disk_metrics_server_time",
        "disk_metrics",
        ["server_id", sa.literal_column("collected_at DESC")],
        unique=False,
    )
    op.create_table(
        "memory_metrics",
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), nullable=False),
        sa.Column("used_bytes", sa.BigInteger(), nullable=False),
        sa.Column("available_bytes", sa.BigInteger(), nullable=False),
        sa.Column("percent", sa.Float(), nullable=False),
        sa.Column("swap_total_bytes", sa.BigInteger(), nullable=True),
        sa.Column("swap_used_bytes", sa.BigInteger(), nullable=True),
        sa.Column("swap_percent", sa.Float(), nullable=True),
        sa.CheckConstraint(
            "percent >= 0 AND percent <= 100", name=op.f("ck_memory_metrics_percent_range")
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_memory_metrics_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["metric_snapshots.id"],
            name=op.f("fk_memory_metrics_snapshot_id_metric_snapshots"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("snapshot_id", name=op.f("pk_memory_metrics")),
    )
    op.create_index(
        "ix_memory_metrics_server_time",
        "memory_metrics",
        ["server_id", sa.literal_column("collected_at DESC")],
        unique=False,
    )
    op.create_table(
        "network_metrics",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("interface", sa.String(length=255), nullable=False),
        sa.Column("bytes_sent_per_sec", sa.Float(), nullable=False),
        sa.Column("bytes_recv_per_sec", sa.Float(), nullable=False),
        sa.Column("packets_sent_per_sec", sa.Float(), nullable=False),
        sa.Column("packets_recv_per_sec", sa.Float(), nullable=False),
        sa.Column("errors_in", sa.BigInteger(), nullable=False),
        sa.Column("errors_out", sa.BigInteger(), nullable=False),
        sa.Column("drops_in", sa.BigInteger(), nullable=False),
        sa.Column("drops_out", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_network_metrics_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["metric_snapshots.id"],
            name=op.f("fk_network_metrics_snapshot_id_metric_snapshots"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_network_metrics")),
        sa.UniqueConstraint("snapshot_id", "interface", name="uq_network_metrics_snapshot_iface"),
    )
    op.create_index(
        "ix_network_metrics_server_time",
        "network_metrics",
        ["server_id", sa.literal_column("collected_at DESC")],
        unique=False,
    )
    op.create_table(
        "process_metrics",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("running", sa.Boolean(), nullable=False),
        sa.Column("instance_count", sa.Integer(), nullable=False),
        sa.Column("cpu_percent", sa.Float(), nullable=False),
        sa.Column("memory_rss_bytes", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_process_metrics_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["metric_snapshots.id"],
            name=op.f("fk_process_metrics_snapshot_id_metric_snapshots"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_process_metrics")),
        sa.UniqueConstraint("snapshot_id", "name", name="uq_process_metrics_snapshot_name"),
    )
    op.create_index(
        "ix_process_metrics_server_time",
        "process_metrics",
        ["server_id", sa.literal_column("collected_at DESC")],
        unique=False,
    )
    op.create_table(
        "service_statuses",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("load_state", sa.String(length=32), nullable=False),
        sa.Column("active_state", sa.String(length=32), nullable=False),
        sa.Column("sub_state", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_service_statuses_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["metric_snapshots.id"],
            name=op.f("fk_service_statuses_snapshot_id_metric_snapshots"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_statuses")),
        sa.UniqueConstraint("snapshot_id", "name", name="uq_service_statuses_snapshot_name"),
    )
    op.create_index(
        "ix_service_statuses_server_time",
        "service_statuses",
        ["server_id", sa.literal_column("collected_at DESC")],
        unique=False,
    )
    op.create_table(
        "recovery_actions",
        sa.Column("server_id", sa.Uuid(), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "dispatched",
                "succeeded",
                "failed",
                "expired",
                "cancelled",
                name="recovery_status",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="queued",
            nullable=False,
        ),
        sa.Column("requested_by_id", sa.Uuid(), nullable=True),
        sa.Column("alert_id", sa.Uuid(), nullable=True),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("output", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "expires_at > requested_at", name=op.f("ck_recovery_actions_expires_after_request")
        ),
        sa.ForeignKeyConstraint(
            ["action_type"],
            ["recovery_action_types.key"],
            name=op.f("fk_recovery_actions_action_type_recovery_action_types"),
        ),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["alerts.id"],
            name=op.f("fk_recovery_actions_alert_id_alerts"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"],
            ["users.id"],
            name=op.f("fk_recovery_actions_requested_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["server_id"],
            ["servers.id"],
            name=op.f("fk_recovery_actions_server_id_servers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recovery_actions")),
    )
    op.create_index(
        "ix_recovery_actions_queued",
        "recovery_actions",
        ["server_id", "requested_at"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "ix_recovery_actions_server_requested",
        "recovery_actions",
        ["server_id", sa.literal_column("requested_at DESC")],
        unique=False,
    )

    # --- Append-only audit log ---
    op.execute(
        """
        CREATE FUNCTION audit_logs_reject_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only (% rejected)', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_append_only
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION audit_logs_reject_change()
        """
    )

    # --- Catalog of recovery action kinds (Phase 9 builds on it) ---
    action_types = sa.table(
        "recovery_action_types",
        sa.column("key", sa.String),
        sa.column("description", sa.Text),
        sa.column("min_role", sa.String),
        sa.column("requires_confirmation", sa.Boolean),
    )
    op.bulk_insert(
        action_types,
        [
            {
                "key": "restart_service",
                "description": "Restart an allowlisted systemd unit (systemctl restart)",
                "min_role": "operator",
                "requires_confirmation": True,
            },
            {
                "key": "restart_container",
                "description": "Restart an allowlisted Docker container",
                "min_role": "operator",
                "requires_confirmation": True,
            },
            {
                "key": "health_check",
                "description": "Run a predefined, read-only health check",
                "min_role": "operator",
                "requires_confirmation": False,
            },
        ],
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_reject_change()")
    op.drop_index("ix_recovery_actions_server_requested", table_name="recovery_actions")
    op.drop_index(
        "ix_recovery_actions_queued",
        table_name="recovery_actions",
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.drop_table("recovery_actions")
    op.drop_index("ix_service_statuses_server_time", table_name="service_statuses")
    op.drop_table("service_statuses")
    op.drop_index("ix_process_metrics_server_time", table_name="process_metrics")
    op.drop_table("process_metrics")
    op.drop_index("ix_network_metrics_server_time", table_name="network_metrics")
    op.drop_table("network_metrics")
    op.drop_index("ix_memory_metrics_server_time", table_name="memory_metrics")
    op.drop_table("memory_metrics")
    op.drop_index("ix_disk_metrics_server_time", table_name="disk_metrics")
    op.drop_table("disk_metrics")
    op.drop_index("ix_cpu_metrics_server_time", table_name="cpu_metrics")
    op.drop_table("cpu_metrics")
    op.drop_index(
        "uq_alerts_active_dedup",
        table_name="alerts",
        postgresql_where=sa.text("status <> 'resolved'"),
    )
    op.drop_index("ix_alerts_status_opened", table_name="alerts")
    op.drop_index("ix_alerts_server_opened", table_name="alerts")
    op.drop_table("alerts")
    op.drop_table("server_recovery_targets")
    op.drop_table("metric_snapshots")
    op.drop_index("uq_log_entries_server_dedup", table_name="log_entries")
    op.drop_index("ix_log_entries_server_time", table_name="log_entries")
    op.drop_index("ix_log_entries_server_level_time", table_name="log_entries")
    op.drop_index("ix_log_entries_message_fts", table_name="log_entries", postgresql_using="gin")
    op.drop_table("log_entries")
    op.drop_index(op.f("ix_alert_rules_server_id"), table_name="alert_rules")
    op.drop_index(op.f("ix_alert_rules_group_id"), table_name="alert_rules")
    op.drop_table("alert_rules")
    op.drop_index(
        "uq_agents_active_server",
        table_name="agents",
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.drop_index(
        "uq_agents_active_machine",
        table_name="agents",
        postgresql_where=sa.text("revoked_at IS NULL AND machine_id IS NOT NULL"),
    )
    op.drop_index("ix_agents_last_seen_at", table_name="agents")
    op.drop_table("agents")
    op.drop_index("ix_servers_status", table_name="servers")
    op.drop_index("ix_servers_labels", table_name="servers", postgresql_using="gin")
    op.drop_index(op.f("ix_servers_group_id"), table_name="servers")
    op.drop_table("servers")
    op.drop_table("enrollment_tokens")
    op.drop_index("ix_audit_logs_resource", table_name="audit_logs")
    op.drop_index("ix_audit_logs_occurred", table_name="audit_logs")
    op.drop_index("ix_audit_logs_actor", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_table("users")
    op.drop_table("server_groups")
    op.drop_table("recovery_action_types")
