import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { apiPost } from "../../api/client";
import { keys } from "../../api/queries";
import { useAuth } from "../../auth/AuthContext";
import type { Alert } from "../../api/types";
import { formatAgo } from "../../lib/format";

function useAlertAction(action: "acknowledge" | "resolve") {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiPost<Alert>(`/v1/alerts/${id}/${action}`),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: keys.alerts });
      void queryClient.invalidateQueries({ queryKey: keys.fleet });
    },
  });
}

function when(alert: Alert): string {
  if (alert.status === "resolved") return `Resolved ${formatAgo(alert.resolved_at)}`;
  if (alert.status === "acknowledged") return `Acknowledged ${formatAgo(alert.acknowledged_at)}`;
  return `Opened ${formatAgo(alert.opened_at)}`;
}

export function AlertList({
  alerts,
  showServer = true,
  empty,
  extra,
}: {
  alerts: Alert[];
  showServer?: boolean;
  empty: string;
  /** Something more to offer next to an alert, e.g. a recovery action. */
  extra?: (alert: Alert) => ReactNode;
}) {
  const { can } = useAuth();
  const acknowledge = useAlertAction("acknowledge");
  const resolve = useAlertAction("resolve");

  if (alerts.length === 0) {
    return <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">{empty}</p>;
  }

  return (
    <ol className="divide-y divide-rule overflow-hidden rounded-md border border-rule bg-surface">
      {alerts.map((alert) => {
        const resolved = alert.status === "resolved";
        const bar = resolved ? "bg-rule" : alert.severity === "critical" ? "bg-critical" : "bg-warning";
        return (
          <li key={alert.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
            <span aria-hidden="true" className={`w-1 self-stretch rounded-full ${bar}`} />
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              <p className={`font-bold ${resolved ? "text-muted" : ""}`}>
                <span className="sr-only">{alert.severity}: </span>
                {alert.title}
              </p>
              <p className="flex flex-wrap gap-x-3 text-sm text-muted">
                <span className={resolved ? "" : alert.severity === "critical" ? "text-critical" : "text-warning"}>
                  {alert.severity === "critical" ? "Critical" : "Warning"}
                </span>
                {showServer && alert.server_id && (
                  <Link to={`/servers/${alert.server_id}`} className="underline-offset-2 hover:underline">
                    {alert.server_name ?? "server"}
                  </Link>
                )}
                {alert.group_name && <span>Group {alert.group_name}</span>}
                <span>{when(alert)}</span>
                {alert.incident_id && (
                  <Link to={`/incidents/${alert.incident_id}`} className="underline underline-offset-2">
                    Incident
                  </Link>
                )}
              </p>
            </div>
            {!resolved && extra?.(alert)}
            {!resolved && can("operator") && (
              <div className="flex gap-2">
                {alert.status === "open" && (
                  <button
                    type="button"
                    onClick={() => acknowledge.mutate(alert.id)}
                    disabled={acknowledge.isPending}
                    className="rounded-md border border-rule px-3 py-1.5 text-sm hover:border-ink disabled:opacity-60"
                  >
                    Acknowledge
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => resolve.mutate(alert.id)}
                  disabled={resolve.isPending}
                  className="rounded-md border border-rule px-3 py-1.5 text-sm hover:border-ink disabled:opacity-60"
                >
                  Resolve
                </button>
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
