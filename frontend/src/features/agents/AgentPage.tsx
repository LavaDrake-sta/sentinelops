import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { useAgent } from "../../api/queries";
import type { AgentDetail } from "../../api/types";
import { StatusLamp } from "../../components/StatusLamp";
import { formatAgo, formatTime } from "../../lib/format";
import { AlertList } from "../alerts/AlertList";
import { IssueList } from "./AgentsPage";
import { reportingSentence } from "./describe";

function Panel({ title, children, note }: { title: string; children: ReactNode; note?: string }) {
  const id = `panel-${title.toLowerCase().replace(/\W+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3 rounded-md border border-rule bg-surface p-4">
      <div className="flex flex-col gap-0.5">
        <h3 id={id} className="font-bold">{title}</h3>
        {note && <p className="text-sm text-muted">{note}</p>}
      </div>
      {children}
    </section>
  );
}

function State({ ok, children }: { ok: boolean | null; children: ReactNode }) {
  const tone = ok === null ? "text-muted" : ok ? "text-healthy" : "text-critical";
  return <span className={`text-sm ${tone}`}>{children}</span>;
}

function Items({ empty, children }: { empty: string; children: ReactNode[] }) {
  if (children.length === 0) return <p className="text-sm text-muted">{empty}</p>;
  return <ul className="flex flex-col divide-y divide-rule">{children}</ul>;
}

function Watching({ d }: { d: AgentDetail }) {
  const old = d.row.watching === null;
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Panel title="Services" note={old ? "From its last report (this agent does not say what it was told to watch)." : undefined}>
        <Items empty="No services watched.">
          {d.services.map((s) => (
            <li key={s.name} className="flex items-center justify-between gap-3 py-1.5">
              <span className="font-mono text-sm">{s.name}</span>
              <State ok={s.state === null ? null : s.ok}>{s.state ?? "not in the last report"}</State>
            </li>
          ))}
        </Items>
      </Panel>
      <Panel title="Processes">
        <Items empty="No processes watched.">
          {d.processes.map((p) => (
            <li key={p.name} className="flex items-center justify-between gap-3 py-1.5">
              <span className="font-mono text-sm">{p.name}</span>
              <State ok={p.running}>
                {p.running === null ? "not in the last report" : p.running ? `running (${p.instances})` : "not running"}
              </State>
            </li>
          ))}
        </Items>
      </Panel>
      <Panel title="Logs" note="Only warnings and errors are sent.">
        <Items empty="No log sources.">
          {[
            ...(d.journald ? [<li key="journald" className="py-1.5 text-sm">System journal (journald)</li>] : []),
            ...d.log_files.map((f) => (
              <li key={f} className="py-1.5 font-mono text-sm">{f}</li>
            )),
          ]}
        </Items>
      </Panel>
      <Panel
        title="Sensitive files"
        note={d.security ? (d.auth_events ? "Also watches logins and sudo." : undefined) : "Host security is off on this agent."}
      >
        <Items empty="No files watched.">
          {d.watched_files.map((f) => (
            <li key={f.path} className="flex items-center justify-between gap-3 py-1.5">
              <span className="break-all font-mono text-sm">{f.path}</span>
              <span className="shrink-0 text-right text-sm">
                {f.last_change_at ? (
                  <span className="text-warning" title={formatTime(f.last_change_at)}>
                    changed {formatAgo(f.last_change_at)}
                  </span>
                ) : (
                  <State ok={f.status === null ? null : f.status === "ok"}>{f.status ?? "no report yet"}</State>
                )}
              </span>
            </li>
          ))}
        </Items>
      </Panel>
    </div>
  );
}

function Facts({ d }: { d: AgentDetail }) {
  const rows: [string, ReactNode][] = [
    ["Agent", d.row.agent_version ?? "–"],
    ["Host name", d.row.hostname ?? "–"],
    ["System", [d.platform, d.platform_release].filter(Boolean).join(" ") || "–"],
    ["Machine id", d.machine_id ? <span className="break-all font-mono text-xs">{d.machine_id}</span> : "–"],
    ["Installed", d.enrolled_at ? formatTime(d.enrolled_at) : "–"],
    ["Booted", d.boot_time ? formatTime(d.boot_time) : "–"],
    [
      "Waiting to send",
      d.row.delivery ? `${d.row.delivery.buffered_snapshots} snapshots, ${d.row.delivery.buffered_logs} log lines` : "–",
    ],
    [
      "Lost (since it started)",
      d.row.delivery ? `${d.row.delivery.dropped_snapshots} snapshots, ${d.row.delivery.dropped_logs} log lines` : "–",
    ],
    ["May restart", d.restart_allowed.length ? d.restart_allowed.join(", ") : "Nothing"],
  ];
  return (
    <Panel title="The agent">
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-muted">{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}

export function AgentPage() {
  const { serverId = "" } = useParams();
  const agent = useAgent(serverId);

  if (agent.isPending) return <p className="text-muted">Loading the agent…</p>;
  if (agent.isError) return <p role="alert" className="text-critical">Could not load this agent.</p>;
  const d = agent.data;
  const row = d.row;

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-2">
        <Link to="/agents" className="text-sm text-muted hover:underline">Agents</Link>
        <div className="flex flex-wrap items-center gap-4">
          <h1 className="text-3xl font-bold tracking-tight">{row.server_name}</h1>
          <StatusLamp status={row.server_status} withLabel />
          <Link to={`/servers/${row.server_id}`} className="ml-auto text-sm underline underline-offset-2">
            Charts, logs and recovery for this server
          </Link>
        </div>
        <p className="text-lg text-muted">{reportingSentence(d)}</p>
      </div>

      <section aria-labelledby="found" className="flex flex-col gap-4">
        <h2 id="found" className="text-xl font-bold">What it found</h2>
        <IssueList issues={row.issues} />
        {d.alerts.length > 0 && <AlertList alerts={d.alerts} showServer={false} empty="" />}
        {d.security_events.length > 0 && (
          <Panel title="Security events" note="Failed logins, refused sudo, new ports and changed files, newest first.">
            <ul className="flex flex-col divide-y divide-rule text-sm">
              {d.security_events.map((e) => (
                <li key={e.id} className="flex justify-between gap-4 py-1.5">
                  <span>{e.message}</span>
                  <span className="shrink-0 text-muted" title={formatTime(e.occurred_at)}>{formatAgo(e.occurred_at)}</span>
                </li>
              ))}
            </ul>
          </Panel>
        )}
        {d.pending_incidents.length > 0 && (
          <Panel title="Incidents waiting for review">
            <ul className="flex flex-col divide-y divide-rule text-sm">
              {d.pending_incidents.map((i) => (
                <li key={i.id} className="flex justify-between gap-4 py-1.5">
                  <Link to={`/incidents/${i.id}`} className="underline underline-offset-2">{i.title}</Link>
                  <span className="shrink-0 text-muted">{formatAgo(i.occurred_at)}</span>
                </li>
              ))}
            </ul>
          </Panel>
        )}
      </section>

      {row.agent_version !== null && (
        <section aria-labelledby="watches" className="flex flex-col gap-4">
          <h2 id="watches" className="text-xl font-bold">What it watches</h2>
          {d.collector_errors.length > 0 && (
            <p className="text-warning">Its last report could not read: {d.collector_errors.join(", ")}.</p>
          )}
          <Watching d={d} />
        </section>
      )}

      {row.agent_version !== null && <Facts d={d} />}
    </div>
  );
}
