import type { AlertMetric, AlertRule, Comparison, ServerGroup, Server } from "../../api/types";

const SYMBOL: Record<Comparison, string> = { gt: ">", gte: "≥", lt: "<", lte: "≤" };

export const METRIC_LABEL: Record<AlertMetric, string> = {
  cpu_percent: "CPU",
  memory_percent: "Memory",
  disk_percent: "Disk",
  heartbeat: "Agent stops reporting",
  service_down: "Watched service down",
  process_down: "Watched process not running",
  error_log_rate: "Error log lines",
  failed_logins: "Failed logins from one address",
  new_listening_port: "New listening port",
  sensitive_file_changed: "Sensitive file changed",
};

/** Metrics compared against a number; the others are on/off states. */
export const NEEDS_THRESHOLD: AlertMetric[] = ["cpu_percent", "memory_percent", "disk_percent", "error_log_rate", "failed_logins"];
/** Metrics whose `resource_filter` narrows what they apply to, with an example. */
export const FILTER_HINT: Partial<Record<AlertMetric, { label: string; placeholder: string }>> = {
  disk_percent: { label: "mounts", placeholder: "/var*" },
  service_down: { label: "names", placeholder: "nginx*" },
  process_down: { label: "names", placeholder: "nginx*" },
  failed_logins: { label: "addresses", placeholder: "203.0.113.*" },
  new_listening_port: { label: "ports", placeholder: "tcp/4*" },
  sensitive_file_changed: { label: "paths", placeholder: "/home/*" },
};
export const SUPPORTS_ANOMALY: AlertMetric[] = ["cpu_percent", "memory_percent"];

export function formatDuration(seconds: number): string {
  if (seconds === 0) return "";
  if (seconds < 60) return `${seconds} s`;
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  return `${Math.round(seconds / 60)} min`;
}

/** "CPU > 90% for 5 min", in the same words the alert titles use. */
export function describeCondition(rule: Pick<AlertRule, "metric" | "detection" | "comparison" | "threshold" | "sensitivity" | "duration_seconds" | "resource_filter">): string {
  const span = formatDuration(rule.duration_seconds);
  const label = METRIC_LABEL[rule.metric];
  const only = rule.resource_filter ? ` (${rule.resource_filter})` : "";

  if (rule.detection === "anomaly") {
    const direction = rule.comparison === "lt" || rule.comparison === "lte" ? "below" : "above";
    return `${label} unusually ${direction} this server's normal (sensitivity ${rule.sensitivity ?? "?"}) over ${span || "5 min"}`;
  }
  switch (rule.metric) {
    case "heartbeat":
      return label;
    case "service_down":
    case "process_down":
      return `${label}${only}${span ? ` for ${span}` : ""}`;
    case "error_log_rate":
      return `More than ${rule.threshold ?? "?"} errors in ${span || "5 min"}`;
    case "failed_logins":
      return `More than ${rule.threshold ?? "?"} failed logins from one address in ${span || "5 min"}${only}`;
    case "new_listening_port":
      return `A new port starts listening${only} (alert open for ${span || "1 h"})`;
    case "sensitive_file_changed":
      return `A watched file changes${only} (alert open for ${span || "1 h"})`;
    default: {
      const symbol = rule.comparison ? SYMBOL[rule.comparison] : "?";
      return `${label}${only} ${symbol} ${rule.threshold ?? "?"}%${span ? ` for ${span}` : ""}`;
    }
  }
}

export function describeScope(
  rule: Pick<AlertRule, "server_id" | "group_id">,
  servers: Server[] | undefined,
  groups: ServerGroup[] | undefined,
): string {
  if (rule.server_id) return servers?.find((s) => s.id === rule.server_id)?.name ?? "One server";
  if (rule.group_id) return `Group ${groups?.find((g) => g.id === rule.group_id)?.name ?? ""}`.trim();
  return "All servers";
}
