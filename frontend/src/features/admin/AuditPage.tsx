import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { apiGet } from "../../api/client";
import type { AuditEntry, Page } from "../../api/types";
import { formatTime } from "../../lib/format";

const FILTERS = [
  { label: "Everything", prefix: "" },
  { label: "Sign-ins", prefix: "auth." },
  { label: "Users", prefix: "user." },
  { label: "Servers", prefix: "server." },
  { label: "Alerts and rules", prefix: "alert" },
  { label: "Incidents", prefix: "incident." },
  { label: "Recovery", prefix: "recovery." },
];

export function AuditPage() {
  const [filter, setFilter] = useState(0);
  const [page, setPage] = useState(0);
  const prefix = FILTERS[filter]!.prefix;
  const pageSize = 50;
  const entries = useQuery({
    queryKey: ["admin", "audit", prefix, page],
    queryFn: () => {
      const params = new URLSearchParams({ limit: String(pageSize), offset: String(page * pageSize) });
      if (prefix) params.set("action", prefix);
      return apiGet<Page<AuditEntry>>(`/v1/audit?${params.toString()}`);
    },
    placeholderData: (previous) => previous,
  });
  const items = entries.data?.items ?? [];
  const total = entries.data?.total ?? 0;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Audit log</h1>
        <p className="text-lg text-muted">Who did what, from where. Entries cannot be edited or deleted, not even by an admin.</p>
      </div>
      <div role="radiogroup" aria-label="What to show" className="inline-flex flex-wrap self-start rounded-md border border-rule bg-surface p-0.5">
        {FILTERS.map((f, i) => (
          <button
            key={f.label}
            type="button"
            role="radio"
            aria-checked={filter === i}
            onClick={() => {
              setFilter(i);
              setPage(0);
            }}
            className={`rounded px-3 py-1.5 text-sm ${filter === i ? "bg-ink text-paper" : "text-muted hover:text-ink"}`}
          >
            {f.label}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto rounded-md border border-rule bg-surface">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-rule text-left text-muted">
              {["When", "Who", "Action", "On", "From", "Result"].map((h) => (
                <th key={h} scope="col" className="px-4 py-2 font-normal">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {items.map((e) => (
              <tr key={e.id}>
                <td className="px-4 py-2 whitespace-nowrap">{formatTime(e.occurred_at)}</td>
                <td className="px-4 py-2">{e.actor_label ?? e.actor_type}</td>
                <th scope="row" className="px-4 py-2 text-left font-bold">{e.action}</th>
                <td className="px-4 py-2 text-muted">
                  {(e.details.name as string | undefined) ?? (e.details.title as string | undefined) ?? (e.details.email as string | undefined) ?? e.resource_type ?? "–"}
                </td>
                <td className="px-4 py-2 text-muted">{e.ip ?? "–"}</td>
                <td className={`px-4 py-2 ${e.success ? "" : "font-bold text-critical"}`}>{e.success ? "Done" : "Refused"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!entries.isPending && items.length === 0 && <p className="px-4 py-3 text-sm text-muted">Nothing recorded yet.</p>}
      </div>
      {total > pageSize && (
        <div className="flex items-center gap-3 text-sm">
          <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)} className="rounded-md border border-rule bg-surface px-3 py-1.5 disabled:opacity-50">
            Newer
          </button>
          <span className="text-muted">
            {page * pageSize + 1}–{Math.min(total, (page + 1) * pageSize)} of {total}
          </span>
          <button type="button" disabled={(page + 1) * pageSize >= total} onClick={() => setPage(page + 1)} className="rounded-md border border-rule bg-surface px-3 py-1.5 disabled:opacity-50">
            Older
          </button>
        </div>
      )}
    </div>
  );
}
