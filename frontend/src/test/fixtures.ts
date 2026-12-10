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
  return { servers: counts(), active_alerts: 0, pending_incidents: 0, groups: [], ...partial };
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
    incident_id: null,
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

export function incident(partial: Partial<import("../api/types").Incident> = {}): import("../api/types").Incident {
  return {
    id: "i1",
    alert_id: "a1",
    server_id: "s1",
    server_name: "web-1",
    severity: "critical",
    title: "web-1: CPU 97% (> 90% for 5 min)",
    rule_name: "CPU above 90% for 5 minutes",
    metric: "cpu_percent",
    trigger_value: 97,
    threshold: 90,
    occurred_at: "2026-12-01T10:00:00Z",
    status: "pending_review",
    reviewed_at: null,
    snapshot_at: "2026-12-01T09:59:55Z",
    context: {
      uptime_seconds: 90_000,
      cpu: { percent: 97, per_core: [97, 97], core_count: 2, load_1m: 3.9, load_5m: 3, load_15m: 2 },
      memory: { total_bytes: 4 * 1024 ** 3, used_bytes: 3 * 1024 ** 3, available_bytes: 1024 ** 3, percent: 75, swap_total_bytes: null, swap_used_bytes: null, swap_percent: null },
      disks: [],
      network: [],
      processes: [],
      services: [{ name: "nginx.service", load_state: "loaded", active_state: "active", sub_state: "running" }],
      top_processes: [
        { pid: 4242, name: "python3", username: "app", status: "running", cpu_percent: 88, memory_rss_bytes: 300_000_000, threads: 8, started_at: null },
      ],
      collector_errors: [],
    },
    logs: [
      { logged_at: "2026-12-01T09:56:00Z", level: "warning", source: "journald", source_name: "nginx.service", message: "slow upstream" },
      { logged_at: "2026-12-01T10:00:10Z", level: "error", source: "file", source_name: "/var/log/app.log", message: "worker timeout" },
    ],
    logs_complete: true,
    review_note: null,
    ...partial,
  } as import("../api/types").Incident;
}
