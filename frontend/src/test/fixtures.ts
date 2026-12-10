import type { FleetSummary, LogEntry, Server, StatusCounts } from "../api/types";

export function counts(partial: Partial<StatusCounts> = {}): StatusCounts {
  const c = { pending: 0, healthy: 0, warning: 0, critical: 0, offline: 0, ...partial };
  return { ...c, total: c.pending + c.healthy + c.warning + c.critical + c.offline };
}

export function server(partial: Partial<Server> = {}): Server {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    name: "web-1",
    description: null,
    group: null,
    environment: "production",
    labels: {},
    status: "healthy",
    recovery_enabled: false,
    agent: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    ...partial,
  };
}

export function summary(partial: Partial<FleetSummary> = {}): FleetSummary {
  return { servers: counts(), active_alerts: 0, groups: [], ...partial };
}

export function logEntry(partial: Partial<LogEntry> = {}): LogEntry {
  return {
    id: 1,
    logged_at: "2026-12-01T10:00:00Z",
    level: "error",
    source: "journald",
    source_name: "nginx.service",
    message: "upstream timed out",
    ...partial,
  };
}

export function alert(partial: Partial<import("../api/types").Alert> = {}): import("../api/types").Alert {
  return {
    id: "a1",
    kind: "rule",
    rule_id: "r1",
    server_id: "s1",
    server_name: "web-1",
    group_id: null,
    group_name: null,
    resource_key: "",
    status: "open",
    severity: "critical",
    title: "web-1: CPU 95% (> 90% for 5 min)",
    details: {},
    trigger_value: 95,
    opened_at: "2026-12-01T10:00:00Z",
    acknowledged_at: null,
    resolved_at: null,
    ...partial,
  };
}

export function alertRule(partial: Partial<import("../api/types").AlertRule> = {}): import("../api/types").AlertRule {
  return {
    id: "r1",
    name: "CPU above 90% for 5 minutes",
    description: null,
    metric: "cpu_percent",
    detection: "threshold",
    comparison: "gt",
    threshold: 90,
    sensitivity: null,
    duration_seconds: 300,
    cooldown_seconds: 300,
    severity: "critical",
    server_id: null,
    group_id: null,
    resource_filter: null,
    enabled: true,
    active_alerts: 0,
    ...partial,
  };
}
