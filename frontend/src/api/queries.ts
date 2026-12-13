/** TanStack Query hooks: one place for query keys, so live updates can invalidate them. */

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { apiGet } from "./client";
import type {
  Alert,
  FleetSecurity,
  SecurityEventKind,
  SecurityEventPage,
  ServerSecurity,
  Incident,
  IncidentStatus,
  IncidentSummary,
  AlertRule,
  AlertState,
  FleetSummary,
  LatestState,
  LogLevel,
  LogPage,
  LogSource,
  AgentDetail,
  AgentPage,
  AgentView,
  Page,
  RecoveryOverview,
  Server,
  ServerGroup,
  ServerVitals,
  SeriesMetric,
  TimeRange,
  TimeSeries,
} from "./types";

export const keys = {
  fleet: ["fleet"] as const,
  fleetSummary: ["fleet", "summary"] as const,
  fleetVitals: ["fleet", "vitals"] as const,
  servers: ["fleet", "servers"] as const,
  groups: ["fleet", "groups"] as const,
  server: (id: string) => ["server", id] as const,
  serverLatest: (id: string) => ["server", id, "latest"] as const,
  serverSeries: (id: string, metric: SeriesMetric, range: TimeRange) =>
    ["server", id, "series", metric, range] as const,
  serverLogs: (id: string, filters: LogFilters) => ["server", id, "logs", filters] as const,
  alerts: ["alerts"] as const,
  alertList: (state: AlertState, serverId: string | null) => ["alerts", "list", state, serverId] as const,
  alertRules: ["alerts", "rules"] as const,
  // Incidents change with alerts, so they live under the same key prefix.
  incidents: (status: IncidentStatus | null, serverId: string | null, since: string | null) =>
    ["alerts", "incidents", status, serverId, since] as const,
  incident: (id: string) => ["alerts", "incident", id] as const,
  security: ["security"] as const,
  serverSecurity: (id: string) => ["security", "server", id] as const,
  securityEvents: (filters: SecurityFilters) => ["security", "events", filters] as const,
  fleetSecurity: ["security", "fleet"] as const,
  recovery: (id: string) => ["recovery", id] as const,
  agents: (view: string, q: string, limit: number) => ["agents", view, q, limit] as const,
  agent: (id: string) => ["agents", "one", id] as const,
};

export interface SecurityFilters {
  serverId: string | null;
  kinds: SecurityEventKind[];
  sourceIp: string | null;
}

export interface LogFilters {
  level: LogLevel | null;
  source: LogSource | null;
  q: string;
}

export function useFleetSummary() {
  return useQuery({ queryKey: keys.fleetSummary, queryFn: () => apiGet<FleetSummary>("/v1/fleet/summary") });
}

export function useFleetVitals() {
  return useQuery({ queryKey: keys.fleetVitals, queryFn: () => apiGet<ServerVitals[]>("/v1/fleet/vitals") });
}

export function useServers() {
  return useQuery({
    queryKey: keys.servers,
    queryFn: () => apiGet<Page<Server>>("/v1/servers?limit=200"),
  });
}

export function useGroups() {
  return useQuery({ queryKey: keys.groups, queryFn: () => apiGet<ServerGroup[]>("/v1/server-groups") });
}

/** pollMs is a fallback for screens that must notice a change even if live updates are down. */
export function useServer(id: string, pollMs?: number) {
  return useQuery({
    queryKey: keys.server(id),
    queryFn: () => apiGet<Server>(`/v1/servers/${id}`),
    refetchInterval: pollMs ?? false,
  });
}

export function useLatest(id: string) {
  return useQuery({
    queryKey: keys.serverLatest(id),
    queryFn: () => apiGet<LatestState>(`/v1/servers/${id}/latest`),
  });
}

export function useSeries(id: string, metric: SeriesMetric, range: TimeRange) {
  return useQuery({
    queryKey: keys.serverSeries(id, metric, range),
    queryFn: () => apiGet<TimeSeries>(`/v1/servers/${id}/timeseries?metric=${metric}&range=${range}`),
    placeholderData: (previous) => previous, // keep the old chart while a new range loads
  });
}

export function useLogs(id: string, filters: LogFilters) {
  return useInfiniteQuery({
    queryKey: keys.serverLogs(id, filters),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: "50" });
      if (filters.level) params.set("level", filters.level);
      if (filters.source) params.set("source", filters.source);
      if (filters.q.trim()) params.set("q", filters.q.trim());
      if (pageParam !== null) params.set("cursor", pageParam);
      return apiGet<LogPage>(`/v1/servers/${id}/logs?${params.toString()}`);
    },
    getNextPageParam: (last) => last.next_cursor,
  });
}

export function useAlerts(state: AlertState, serverId: string | null = null, limit = 100) {
  const params = new URLSearchParams({ state, limit: String(limit) });
  if (serverId) params.set("server_id", serverId);
  return useQuery({
    queryKey: keys.alertList(state, serverId),
    queryFn: () => apiGet<Page<Alert>>(`/v1/alerts?${params.toString()}`),
  });
}

export function useAlertRules() {
  return useQuery({ queryKey: keys.alertRules, queryFn: () => apiGet<AlertRule[]>("/v1/alert-rules") });
}

export function useIncidents(
  { status = null, serverId = null, since = null }: { status?: IncidentStatus | null; serverId?: string | null; since?: string | null } = {},
) {
  const params = new URLSearchParams({ limit: "100" });
  if (status) params.set("status", status);
  if (serverId) params.set("server_id", serverId);
  if (since) params.set("since", since);
  return useQuery({
    queryKey: keys.incidents(status, serverId, since),
    queryFn: () => apiGet<Page<IncidentSummary>>(`/v1/incidents?${params.toString()}`),
  });
}

export function useIncident(id: string) {
  return useQuery({ queryKey: keys.incident(id), queryFn: () => apiGet<Incident>(`/v1/incidents/${id}`) });
}

export function useServerSecurity(id: string) {
  return useQuery({ queryKey: keys.serverSecurity(id), queryFn: () => apiGet<ServerSecurity>(`/v1/servers/${id}/security`) });
}

export function useAgents(view: AgentView, q: string, limit: number) {
  return useQuery({
    queryKey: keys.agents(view, q, limit),
    queryFn: () => {
      const params = new URLSearchParams({ view, limit: String(limit) });
      if (q) params.set("q", q);
      return apiGet<AgentPage>(`/v1/agents?${params}`);
    },
    placeholderData: (previous) => previous, // keep the list while a search refines it
    refetchInterval: 15_000, // reporting counts move with every agent report
  });
}

export function useAgent(id: string) {
  return useQuery({
    queryKey: keys.agent(id),
    queryFn: () => apiGet<AgentDetail>(`/v1/agents/${id}`),
    refetchInterval: 15_000,
  });
}

export function useRecovery(id: string) {
  return useQuery({
    queryKey: keys.recovery(id),
    queryFn: () => apiGet<RecoveryOverview>(`/v1/servers/${id}/recovery`),
    // Live updates refresh it; polling covers a dropped connection while something runs.
    refetchInterval: (query) =>
      query.state.data?.actions.some((a) => a.status === "queued" || a.status === "dispatched") ? 3_000 : false,
  });
}

export function useFleetSecurity() {
  return useQuery({ queryKey: keys.fleetSecurity, queryFn: () => apiGet<FleetSecurity>("/v1/security/summary") });
}

export function useSecurityEvents(filters: SecurityFilters) {
  return useInfiniteQuery({
    queryKey: keys.securityEvents(filters),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: "50" });
      if (filters.serverId) params.set("server_id", filters.serverId);
      for (const kind of filters.kinds) params.append("kind", kind);
      if (filters.sourceIp) params.set("source_ip", filters.sourceIp);
      if (pageParam !== null) params.set("cursor", pageParam);
      return apiGet<SecurityEventPage>(`/v1/security/events?${params.toString()}`);
    },
    getNextPageParam: (last) => last.next_cursor,
  });
}
