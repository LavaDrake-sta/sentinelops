import { Link } from "react-router-dom";

import { useFleetSummary, useFleetVitals, useServers } from "../../api/queries";
import type { GroupHealth, Server, ServerVitals, StatusCounts } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { StatusLamp } from "../../components/StatusLamp";
import { formatAgo, formatPercent } from "../../lib/format";

const UNGROUPED = "__ungrouped__";

/** "3 servers: 2 healthy, 1 offline." A sentence reads faster than five number tiles. */
export function fleetSentence(counts: StatusCounts, activeAlerts: number): string {
  if (counts.total === 0) return "No servers yet.";
  const parts = (["critical", "warning", "offline", "healthy", "pending"] as const)
    .filter((key) => counts[key] > 0)
    .map((key) => `${counts[key]} ${key === "pending" ? "waiting for an agent" : key}`);
  const servers = `${counts.total} ${counts.total === 1 ? "server" : "servers"}`;
  const alerts =
    activeAlerts === 0 ? "No open alerts." : `${activeAlerts} open ${activeAlerts === 1 ? "alert" : "alerts"}.`;
  return `${servers}: ${parts.join(", ")}. ${alerts}`;
}

function groupHealthText(group: GroupHealth): string {
  // "Up" = still reporting, whatever its alerts: the same rule the alert engine uses.
  const { healthy, warning, critical, total } = group.servers;
  const base = `${healthy + warning + critical} of ${total} up`;
  if (group.min_healthy_servers === null) return `${base}.`;
  return group.degraded
    ? `${base}. Needs at least ${group.min_healthy_servers}.`
    : `${base}. Minimum ${group.min_healthy_servers}.`;
}

function Meter({ label, value }: { label: string; value: number | null | undefined }) {
  const pct = Math.max(0, Math.min(100, value ?? 0));
  const tone = pct >= 90 ? "bg-critical" : pct >= 75 ? "bg-warning" : "bg-ink/70";
  return (
    <div className="flex items-center gap-2 text-xs text-muted">
      <span className="w-9 shrink-0">{label}</span>
      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-rule">
        <span className={`block h-full ${tone}`} style={{ width: `${pct}%` }} />
      </span>
      <span className="w-9 shrink-0 text-right text-ink">{formatPercent(value)}</span>
    </div>
  );
}

function ServerLamp({ server, vitals }: { server: Server; vitals: ServerVitals | undefined }) {
  const offline = server.status === "offline";
  return (
    <li>
      <Link
        to={`/servers/${server.id}`}
        className="group flex h-full flex-col gap-3 rounded-md border border-rule bg-surface p-4 transition-colors hover:border-ink/40"
      >
        <span className="flex items-center gap-2.5">
          <StatusLamp status={server.status} size="md" />
          <span className="truncate font-bold group-hover:underline">{server.name}</span>
          <span className="ml-auto text-xs text-muted">{server.environment}</span>
        </span>
        {offline && vitals && (
          <span className="text-sm">Last report {formatAgo(server.agent?.last_seen_at)}. Values below are from then.</span>
        )}
        {vitals ? (
          <span className={`flex flex-col gap-1.5 ${offline ? "opacity-45 grayscale" : ""}`}>
            <Meter label="CPU" value={vitals.cpu_percent} />
            <Meter label="RAM" value={vitals.memory_percent} />
            <Meter label="Disk" value={vitals.disk_max_percent} />
          </span>
        ) : (
          <span className="text-sm text-muted">
            {server.status === "pending" ? "Waiting for the agent's first report." : "No data yet."}
          </span>
        )}
      </Link>
    </li>
  );
}

function Rack({
  title,
  subtitle,
  degraded,
  servers,
  vitals,
}: {
  title: string;
  subtitle: string;
  degraded: boolean;
  servers: Server[];
  vitals: Map<string, ServerVitals>;
}) {
  const headingId = `rack-${title.replace(/\W+/g, "-")}`;
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h2 id={headingId} className="text-lg font-bold">
          {title}
        </h2>
        <p className={`text-sm ${degraded ? "font-bold text-critical" : "text-muted"}`}>{subtitle}</p>
      </div>
      {servers.length === 0 ? (
        <p className="rounded-md border border-dashed border-rule p-4 text-sm text-muted">No servers in this group.</p>
      ) : (
        <ul
          className={`grid gap-2 sm:grid-cols-2 lg:grid-cols-3 ${
            degraded ? "rounded-lg border-l-4 border-critical pl-3" : ""
          }`}
        >
          {servers.map((server) => (
            <ServerLamp key={server.id} server={server} vitals={vitals.get(server.id)} />
          ))}
        </ul>
      )}
    </section>
  );
}

export function FleetPage() {
  const summary = useFleetSummary();
  const servers = useServers();
  const vitals = useFleetVitals();
  const { can } = useAuth();

  if (summary.isPending || servers.isPending) {
    return <p className="text-muted">Loading the fleet…</p>;
  }
  if (summary.isError || servers.isError) {
    return (
      <p role="alert" className="text-critical">
        Could not load the fleet. Check that the API is running, then reload the page.
      </p>
    );
  }

  const vitalsById = new Map((vitals.data ?? []).map((v) => [v.server_id, v]));
  const byGroup = new Map<string, Server[]>();
  for (const server of servers.data.items) {
    const key = server.group?.id ?? UNGROUPED;
    byGroup.set(key, [...(byGroup.get(key) ?? []), server]);
  }
  const ungrouped = byGroup.get(UNGROUPED) ?? [];

  return (
    <div className="flex flex-col gap-10">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-2">
          <h1 className="text-3xl font-bold tracking-tight">Fleet</h1>
          <p className="max-w-[70ch] text-lg text-muted">
            {fleetSentence(summary.data.servers, summary.data.active_alerts)}
          </p>
        </div>
        {/* Always reachable for admins (it left the top menu); the empty fleet has its own, bigger one. */}
        {can("admin") && summary.data.servers.total > 0 && (
          <Link to="/servers/new" className="shrink-0 rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/90">
            Add server
          </Link>
        )}
      </div>

      {summary.data.servers.total === 0 ? (
        <div className="flex flex-col items-start gap-3 rounded-md border border-dashed border-rule bg-surface p-6">
          <p>Nothing is monitored yet. Add a server, run one command on it, and it shows up here.</p>
          <Link to="/servers/new" className="rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/90">
            Add a server
          </Link>
        </div>
      ) : (
        <>
          {summary.data.groups.map((group) => (
            <Rack
              key={group.id}
              title={group.name}
              subtitle={groupHealthText(group)}
              degraded={group.degraded}
              servers={byGroup.get(group.id) ?? []}
              vitals={vitalsById}
            />
          ))}
          {ungrouped.length > 0 && (
            <Rack
              title="Not in a group"
              subtitle={`${ungrouped.length} ${ungrouped.length === 1 ? "server" : "servers"}.`}
              degraded={false}
              servers={ungrouped}
              vitals={vitalsById}
            />
          )}
        </>
      )}
    </div>
  );
}
