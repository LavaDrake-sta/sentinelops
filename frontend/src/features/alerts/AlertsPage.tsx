import { useSearchParams, Link } from "react-router-dom";

import { useAlerts } from "../../api/queries";
import type { Alert } from "../../api/types";
import { AlertList } from "./AlertList";

/** "2 active alerts: 1 critical, 1 warning. 1 acknowledged." */
export function alertsSentence(alerts: Alert[]): string {
  if (alerts.length === 0) return "No active alerts.";
  const critical = alerts.filter((a) => a.severity === "critical").length;
  const warning = alerts.length - critical;
  const acked = alerts.filter((a) => a.status === "acknowledged").length;
  const parts = [critical && `${critical} critical`, warning && `${warning} warning`].filter(Boolean);
  const noun = alerts.length === 1 ? "active alert" : "active alerts";
  return `${alerts.length} ${noun}: ${parts.join(", ")}.${acked ? ` ${acked} acknowledged.` : ""}`;
}

export function AlertsPage() {
  const [params, setParams] = useSearchParams();
  const history = params.get("view") === "history";
  const alerts = useAlerts(history ? "resolved" : "active");
  const items = alerts.data?.items ?? [];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <h1 className="text-3xl font-bold tracking-tight">Alerts</h1>
          {!history && alerts.data && <p className="text-lg text-muted">{alertsSentence(items)}</p>}
        </div>
        <Link to="/alerts/rules" className="rounded-md border border-rule bg-surface px-4 py-2 text-sm hover:border-ink">
          Alert rules
        </Link>
      </div>

      <div role="tablist" aria-label="Alert views" className="flex gap-6 border-b border-rule">
        {[
          { id: "active", label: "Active", on: !history },
          { id: "history", label: "Resolved", on: history },
        ].map((tab) => (
          <button
            key={tab.id}
            role="tab"
            type="button"
            aria-selected={tab.on}
            onClick={() => setParams(tab.id === "history" ? { view: "history" } : {})}
            className={`-mb-px border-b-2 pb-2 ${tab.on ? "border-ink font-bold" : "border-transparent text-muted hover:text-ink"}`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div role="tabpanel">
        {alerts.isPending ? (
          <p className="text-muted">Loading alerts…</p>
        ) : alerts.isError ? (
          <p role="alert" className="text-critical">Could not load alerts. Check that the backend is running.</p>
        ) : (
          <AlertList
            alerts={items}
            empty={history ? "Nothing resolved yet." : "No active alerts. Every rule is quiet."}
          />
        )}
      </div>
    </div>
  );
}
