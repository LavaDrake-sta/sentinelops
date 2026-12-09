/** TanStack Query hooks: one place for query keys, so live updates can invalidate them. */

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { apiGet } from "./client";
import type {
  FleetSummary,
  LatestState,
  LogLevel,
  LogPage,
  LogSource,
  Page,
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
};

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
    initialPageParam: null as number | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: "50" });
      if (filters.level) params.set("level", filters.level);
      if (filters.source) params.set("source", filters.source);
      if (filters.q.trim()) params.set("q", filters.q.trim());
      if (pageParam !== null) params.set("before_id", String(pageParam));
      return apiGet<LogPage>(`/v1/servers/${id}/logs?${params.toString()}`);
    },
    getNextPageParam: (last) => last.next_before_id,
  });
}
