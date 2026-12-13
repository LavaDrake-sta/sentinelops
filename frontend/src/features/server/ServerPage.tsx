import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { useAlertRules, useAlerts, useIncidents, useLatest, useRecovery, useSeries, useServer } from "../../api/queries";
import type { Alert, AlertMetric, AlertRule, IncidentSummary, Server, TimeRange } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { StatusLamp } from "../../components/StatusLamp";
import { formatAgo, formatBytes, formatUptime } from "../../lib/format";
import { AlertList } from "../alerts/AlertList";
import { ActionButton, RecoveryTab } from "../recovery/RecoveryTab";
import { SecurityTab } from "../security/SecurityTab";
import { LogsPanel } from "./LogsPanel";
import { type ChartThreshold, MetricChart } from "./MetricChart";
import { DisksTable, ProcessesTable, ServicesTable, TopProcessesTable } from "./ResourceTables";

const RANGES: { value: TimeRange; label: string }[] = [
  { value: "1h", label: "1 hour" },
  { value: "6h", label: "6 hours" },
  { value: "24h", label: "24 hours" },
  { value: "7d", label: "7 days" },
];

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col">
      <dt className="text-xs text-muted">{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function ActiveAlerts({ server }: { server: Server }) {
  const serverId = server.id;
  const alerts = useAlerts("active", serverId);
  const recovery = useRecovery(serverId);
  const { can } = useAuth();
  const items = alerts.data?.items ?? [];
  if (items.length === 0) return null;
  // "nginx.service is down" + restarting nginx.service is allowed -> offer it right here.
  const restartFor = (alert: Alert) => {
    const o = recovery.data;
    if (!o?.enabled || !can("operator")) return null;
    const target = o.targets.find((t) => t.action_type === "restart_service" && t.target === alert.resource_key);
    return target ? (
      <ActionButton overview={o} serverName={server.name} target={target} alertId={alert.id} compact />
    ) : null;
  };
  return (
    <section aria-label="Active alerts" className="flex flex-col gap-2">
      <h2 className="font-bold">
        {items.length === 1 ? "1 active alert" : `${items.length} active alerts`}
      </h2>
      <AlertList alerts={items} showServer={false} empty="" extra={restartFor} />
    </section>
  );
}

const RANGE_MS: Record<TimeRange, number> = { "1h": 3_600_000, "6h": 21_600_000, "24h": 86_400_000, "7d": 604_800_000 };

/** Fixed-limit rules that apply to this server and this metric, as lines on its chart. */
export function thresholdsFor(rules: AlertRule[] | undefined, server: Server, metric: AlertMetric): ChartThreshold[] {
  const seen = new Set<string>();
  const out: ChartThreshold[] = [];
  for (const rule of rules ?? []) {
    const applies =
      rule.server_id === server.id ||
      (rule.group_id !== null && rule.group_id === server.group?.id) ||
      (rule.server_id === null && rule.group_id === null);
    if (!rule.enabled || rule.detection !== "threshold" || rule.metric !== metric || !applies) continue;
    if (rule.threshold === null || rule.comparison === null) continue;
    const key = `${rule.comparison}${rule.threshold}${rule.severity}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ value: rule.threshold, comparison: rule.comparison, severity: rule.severity });
  }
  return out;
}

function Metrics({ server }: { server: Server }) {
  const serverId = server.id;
  const [range, setRange] = useState<TimeRange>("1h");
  const rules = useAlertRules();
  // Rounded to the minute so the query key does not change on every render.
  const since = new Date(Math.floor(Date.now() / 60_000) * 60_000 - RANGE_MS[range]).toISOString();
  const incidents = useIncidents({ serverId, since }).data?.items ?? [];
  const forMetric = (metric: AlertMetric): IncidentSummary[] => incidents.filter((i) => i.metric === metric);
  const latest = useLatest(serverId);
  const cpu = useSeries(serverId, "cpu", range);
  const memory = useSeries(serverId, "memory", range);
  const disk = useSeries(serverId, "disk", range);
  const network = useSeries(serverId, "network", range);
  const now = latest.data;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-3">
        <div role="radiogroup" aria-label="Time range" className="inline-flex rounded-md border border-rule bg-surface p-0.5">
          {RANGES.map((r) => (
            <button
              key={r.value}
              type="button"
              role="radio"
              aria-checked={range === r.value}
              onClick={() => setRange(r.value)}
              className={`rounded px-3 py-1.5 text-sm ${range === r.value ? "bg-ink text-paper" : "text-muted hover:text-ink"}`}
            >
              {r.label}
            </button>
          ))}
        </div>
        {now?.cpu && now.memory && (
          <p className="text-sm text-muted">
            Now: CPU {Math.round(now.cpu.percent)}% of {now.cpu.core_count} cores, memory{" "}
            {formatBytes(now.memory.used_bytes)} of {formatBytes(now.memory.total_bytes)}
            {now.cpu.load_1m !== null && `, load ${now.cpu.load_1m.toFixed(2)}`}.
          </p>
        )}
      </div>

      {now && now.collector_errors.length > 0 && (
        <p role="status" className="rounded-md border border-warning bg-surface p-3 text-sm">
          The agent could not read: {now.collector_errors.join(", ")}. The rest of the data is current.
        </p>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <MetricChart
          title="CPU"
          data={cpu.data}
          loading={cpu.isPending}
          thresholds={thresholdsFor(rules.data, server, "cpu_percent")}
          incidents={forMetric("cpu_percent")}
        />
        <MetricChart
          title="Memory"
          data={memory.data}
          loading={memory.isPending}
          thresholds={thresholdsFor(rules.data, server, "memory_percent")}
          incidents={forMetric("memory_percent")}
        />
        <MetricChart
          title="Disk usage"
          data={disk.data}
          loading={disk.isPending}
          thresholds={thresholdsFor(rules.data, server, "disk_percent")}
          incidents={forMetric("disk_percent")}
        />
        <MetricChart title="Network" data={network.data} loading={network.isPending} />
      </div>

      {now && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="lg:col-span-2">
            <DisksTable disks={now.disks} />
          </div>
          <ServicesTable services={now.services} />
          <ProcessesTable processes={now.processes} />
          {now.top_processes.length > 0 && (
            <div className="lg:col-span-2">
              <TopProcessesTable processes={now.top_processes} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ServerPage() {
  const { serverId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const requested = params.get("tab");
  const tab = requested === "logs" || requested === "security" || requested === "recovery" ? requested : "metrics";
  const server = useServer(serverId);
  const latest = useLatest(serverId);

  if (server.isPending) return <p className="text-muted">Loading server…</p>;
  if (server.isError) {
    return (
      <div className="flex flex-col gap-3">
        <p role="alert">This server does not exist, or it was deleted.</p>
        <Link to="/" className="underline">Back to the fleet</Link>
      </div>
    );
  }

  const s = server.data;
  const labels = Object.entries(s.labels);

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-4">
        <Link to="/" className="self-start text-sm text-muted hover:text-ink">Fleet</Link>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="text-3xl font-bold tracking-tight">{s.name}</h1>
          <span className="inline-flex items-center gap-2 rounded-full border border-rule bg-surface px-3 py-1 text-sm">
            <StatusLamp status={s.status} withLabel />
          </span>
        </div>
        <dl className="grid grid-cols-2 gap-x-8 gap-y-3 text-sm sm:grid-cols-3 lg:grid-cols-6">
          <Fact term="Group">{s.group?.name ?? "None"}</Fact>
          <Fact term="Environment">{s.environment}</Fact>
          <Fact term="Last report">{formatAgo(s.agent?.last_seen_at)}</Fact>
          <Fact term="Uptime">{formatUptime(latest.data?.uptime_seconds)}</Fact>
          <Fact term="System">
            {s.agent?.platform ? (
              <span className="block truncate" title={`${s.agent.platform} ${s.agent.platform_release ?? ""}`}>
                {s.agent.platform} {s.agent.platform_release?.split("-")[0]}
              </span>
            ) : (
              "Unknown"
            )}
          </Fact>
          <Fact term="Agent">{s.agent?.agent_version ? `v${s.agent.agent_version}` : "Not installed"}</Fact>
        </dl>
        {labels.length > 0 && (
          <ul aria-label="Labels" className="flex flex-wrap gap-2">
            {labels.map(([key, value]) => (
              <li key={key} className="rounded border border-rule bg-surface px-2 py-0.5 text-xs">
                {key}={value}
              </li>
            ))}
          </ul>
        )}
      </div>

      <ActiveAlerts server={s} />

      <div className="flex flex-col gap-6">
        <div role="tablist" aria-label="Server views" className="flex gap-6 border-b border-rule">
          {(["metrics", "logs", "security", "recovery"] as const).map((t) => (
            <button
              key={t}
              role="tab"
              type="button"
              aria-selected={tab === t}
              onClick={() => setParams(t === "metrics" ? {} : { tab: t })}
              className={`-mb-px border-b-2 pb-2 ${tab === t ? "border-ink font-bold" : "border-transparent text-muted hover:text-ink"}`}
            >
              {{ metrics: "Metrics", logs: "Logs", security: "Security", recovery: "Recovery" }[t]}
            </button>
          ))}
        </div>
        <div role="tabpanel">{tab === "metrics" ? (
            <Metrics server={s} />
          ) : tab === "logs" ? (
            <LogsPanel serverId={serverId} />
          ) : tab === "security" ? (
            <SecurityTab serverId={serverId} />
          ) : (
            <RecoveryTab server={s} />
          )}</div>
      </div>
    </div>
  );
}
