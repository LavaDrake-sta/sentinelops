import type { AgentDetail, AgentPage, AgentRow } from "../../api/types";
import { formatAgo } from "../../lib/format";

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** "40 agents: 37 fine, 2 need attention, 1 not reporting." */
export function fleetAgentsSentence(s: AgentPage["summary"]): string {
  if (s.total === 0) return "No servers yet. Add one to install its agent.";
  const parts = [`${s.ok} fine`];
  if (s.needs_attention) parts.push(`${s.needs_attention} ${s.needs_attention === 1 ? "needs" : "need"} attention`);
  if (s.not_reporting) parts.push(`${s.not_reporting} not reporting`);
  if (s.no_agent) parts.push(`${s.no_agent} waiting for an agent`);
  return `${plural(s.total, "server")}: ${parts.join(", ")}.`;
}

/** "58 of 60" — or just the count when the agent does not say its interval. */
export function reportingShort(row: AgentRow): string {
  const r = row.reporting;
  if (row.agent_version === null) return "–";
  return r.expected !== null ? `${r.received} of ${r.expected}` : `${r.received}`;
}

/** "Reports every 15 s. 60 of 60 reports arrived in the last 15 minutes. Last report 4 s ago, from 10.0.1.12." */
export function reportingSentence(d: AgentDetail, now: number = Date.now()): string {
  const row = d.row;
  if (row.agent_version === null) return "No agent has reported from this server yet.";
  const parts: string[] = [];
  if (row.interval_seconds) parts.push(`Reports every ${row.interval_seconds} s.`);
  const r = row.reporting;
  parts.push(
    r.expected !== null
      ? `${r.received} of ${r.expected} reports arrived in the last ${r.window_minutes} minutes.`
      : `${plural(r.received, "report")} arrived in the last ${r.window_minutes} minutes.`,
  );
  if (row.last_seen_at) {
    parts.push(`Last report ${formatAgo(row.last_seen_at, now)}${row.last_ip ? `, from ${row.last_ip}` : ""}.`);
  }
  return parts.join(" ");
}

/** "2 services, 1 process, 2 log sources, 6 files" */
export function watchingShort(row: AgentRow): string {
  const w = row.watching;
  if (!w) return row.agent_version ? "Not reported (agent before 0.6)" : "–";
  return [
    plural(w.services, "service"),
    plural(w.processes, "process", "processes"),
    plural(w.log_sources, "log source"),
    plural(w.watched_files, "file"),
  ].join(", ");
}
