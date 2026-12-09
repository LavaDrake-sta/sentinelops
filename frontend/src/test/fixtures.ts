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
