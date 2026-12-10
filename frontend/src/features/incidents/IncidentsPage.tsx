import { Link, useSearchParams } from "react-router-dom";

import { useIncidents } from "../../api/queries";
import type { IncidentStatus } from "../../api/types";
import { formatTime } from "../../lib/format";

const VIEWS: { id: string; label: string; status: IncidentStatus | null }[] = [
  { id: "pending", label: "Waiting for review", status: "pending_review" },
  { id: "reviewed", label: "Reviewed", status: "reviewed" },
  { id: "all", label: "All", status: null },
];

export function IncidentsPage() {
  const [params, setParams] = useSearchParams();
  const view = VIEWS.find((v) => v.id === params.get("view")) ?? VIEWS[0]!;
  const incidents = useIncidents({ status: view.status });
  const items = incidents.data?.items ?? [];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Incidents</h1>
        <p className="max-w-3xl text-lg text-muted">
          Every alert on a server pins an incident with what the server looked like at that moment. It stays here until
          someone reviews it.
        </p>
      </div>

      <div role="tablist" aria-label="Incident views" className="flex gap-6 border-b border-rule">
        {VIEWS.map((v) => (
          <button
            key={v.id}
            role="tab"
            type="button"
            aria-selected={v.id === view.id}
            onClick={() => setParams(v.id === "pending" ? {} : { view: v.id })}
            className={`-mb-px border-b-2 pb-2 ${v.id === view.id ? "border-ink font-bold" : "border-transparent text-muted hover:text-ink"}`}
          >
            {v.label}
          </button>
        ))}
      </div>

      <div role="tabpanel">
        {incidents.isPending ? (
          <p className="text-muted">Loading incidents…</p>
        ) : incidents.isError ? (
          <p role="alert" className="text-critical">Could not load incidents. Check that the backend is running.</p>
        ) : items.length === 0 ? (
          <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">
            {view.status === "pending_review" ? "Nothing waiting for review." : "No incidents here."}
          </p>
        ) : (
          <ol className="divide-y divide-rule overflow-hidden rounded-md border border-rule bg-surface">
            {items.map((incident) => (
              <li key={incident.id}>
                <Link to={`/incidents/${incident.id}`} className="flex items-center gap-4 px-4 py-3 hover:bg-paper/60">
                  <span
                    aria-hidden="true"
                    className={`w-1 self-stretch rounded-full ${incident.severity === "critical" ? "bg-critical" : "bg-warning"}`}
                  />
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="font-bold">{incident.title}</span>
                    <span className="flex flex-wrap gap-x-3 text-sm text-muted">
                      <span>{formatTime(incident.occurred_at)}</span>
                      <span>{incident.server_name}</span>
                      {incident.rule_name && <span>{incident.rule_name}</span>}
                    </span>
                  </span>
                  <span className={`text-sm ${incident.status === "pending_review" ? "font-bold" : "text-muted"}`}>
                    {incident.status === "pending_review" ? "Waiting for review" : "Reviewed"}
                  </span>
                </Link>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
