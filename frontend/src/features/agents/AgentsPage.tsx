import { useState } from "react";
import { Link } from "react-router-dom";

import { useAgents } from "../../api/queries";
import type { AgentIssue, AgentRow, AgentView } from "../../api/types";
import { StatusLamp } from "../../components/StatusLamp";
import { formatAgo, formatTime } from "../../lib/format";
import { fleetAgentsSentence, reportingShort } from "./describe";

const PAGE = 50;
const LEVEL_TONE: Record<AgentIssue["level"], string> = {
  critical: "text-critical",
  warning: "text-warning",
  info: "text-muted",
};

export function IssueList({ issues, max }: { issues: AgentIssue[]; max?: number }) {
  if (issues.length === 0) return <span className="text-muted">Nothing found</span>;
  const shown = max ? issues.slice(0, max) : issues;
  return (
    <ul className="flex flex-col gap-0.5">
      {shown.map((issue) => (
        <li key={`${issue.kind}:${issue.text}`} className={LEVEL_TONE[issue.level]}>
          <span className="sr-only">{issue.level}: </span>
          {issue.text}
        </li>
      ))}
      {max && issues.length > max && <li className="text-muted">and {issues.length - max} more</li>}
    </ul>
  );
}

function Row({ row }: { row: AgentRow }) {
  return (
    <tr className="align-top">
      <th scope="row" className="px-4 py-3 text-left font-normal">
        <Link to={`/agents/${row.server_id}`} className="flex flex-col gap-0.5 hover:underline">
          <span className="flex items-center gap-2 font-bold">
            <StatusLamp status={row.server_status} />
            {row.server_name}
          </span>
          <span className="text-sm text-muted">
            {[row.group_name, row.environment].filter(Boolean).join(", ")}
          </span>
        </Link>
      </th>
      <td className="whitespace-nowrap px-4 py-3" title={row.last_seen_at ? formatTime(row.last_seen_at) : undefined}>
        {row.last_seen_at ? formatAgo(row.last_seen_at) : "Never"}
      </td>
      <td className="whitespace-nowrap px-4 py-3 tabular-nums">{reportingShort(row)}</td>
      <td className="px-4 py-3 text-sm">
        <IssueList issues={row.issues} max={3} />
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-sm text-muted">{row.agent_version ?? "–"}</td>
    </tr>
  );
}

export function AgentsPage() {
  const [view, setView] = useState<AgentView>("attention");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const agents = useAgents(view, query.trim(), limit);
  const s = agents.data?.summary;

  const views: { key: AgentView; label: string }[] = [
    { key: "attention", label: `Needs attention${s ? ` (${s.needs_attention})` : ""}` },
    { key: "not_reporting", label: `Not reporting${s ? ` (${s.not_reporting + s.no_agent})` : ""}` },
    { key: "outdated", label: "Outdated agent" },
    { key: "all", label: `All${s ? ` (${s.total})` : ""}` },
  ];
  const pick = (next: AgentView) => {
    setView(next);
    setLimit(PAGE);
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Agents</h1>
        <p className="text-lg text-muted">
          {s ? fleetAgentsSentence(s) : "Loading agents…"}
          {s?.newest_version && <span className="text-base"> Newest agent: {s.newest_version}.</span>}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Show" className="inline-flex rounded-md border border-rule bg-surface p-1">
          {views.map((v) => (
            <button
              key={v.key}
              type="button"
              aria-pressed={view === v.key}
              onClick={() => pick(v.key)}
              className={`rounded px-3 py-1.5 text-sm ${view === v.key ? "bg-ink text-white" : "text-muted hover:text-ink"}`}
            >
              {v.label}
            </button>
          ))}
        </div>
        <label className="flex items-center gap-2 text-sm">
          <span className="sr-only">Find a server</span>
          <input
            type="search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setLimit(PAGE);
            }}
            placeholder="Find a server, host or address"
            className="w-72 rounded-md border border-rule bg-surface px-3 py-1.5"
          />
        </label>
      </div>

      {agents.isError && <p role="alert" className="text-critical">Could not load the agents.</p>}
      {agents.data && agents.data.items.length === 0 && (
        <p className="rounded-md border border-dashed border-rule bg-surface p-6 text-muted">
          {query
            ? `No server matches "${query}" here.`
            : view === "attention"
              ? "Every agent is reporting and nothing needs a look."
              : "Nothing in this view."}
        </p>
      )}
      {agents.data && agents.data.items.length > 0 && (
        <div className="overflow-x-auto rounded-md border border-rule bg-surface">
          <table className="w-full">
            <caption className="sr-only">Agents, the ones that need a look first</caption>
            <thead>
              <tr className="border-b border-rule text-left text-sm text-muted">
                <th scope="col" className="px-4 py-2 font-normal">Server</th>
                <th scope="col" className="px-4 py-2 font-normal">Last report</th>
                <th scope="col" className="px-4 py-2 font-normal" title="Reports received in the last 15 minutes, of those its interval promises">
                  Reports, 15 min
                </th>
                <th scope="col" className="px-4 py-2 font-normal">What it found</th>
                <th scope="col" className="px-4 py-2 font-normal">Agent</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {agents.data.items.map((row) => <Row key={row.server_id} row={row} />)}
            </tbody>
          </table>
        </div>
      )}
      {agents.data && agents.data.total > agents.data.items.length && (
        <button
          type="button"
          onClick={() => setLimit(limit + PAGE)}
          className="self-start rounded-md border border-rule bg-surface px-4 py-2 text-sm hover:border-ink"
        >
          Show {Math.min(PAGE, agents.data.total - agents.data.items.length)} more of {agents.data.total}
        </button>
      )}
    </div>
  );
}
