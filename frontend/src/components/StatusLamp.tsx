import type { ServerStatus } from "../api/types";

const LABELS: Record<ServerStatus, string> = {
  pending: "Waiting for agent",
  healthy: "Healthy",
  warning: "Warning",
  critical: "Critical",
  offline: "Offline",
};

const COLORS: Record<ServerStatus, string> = {
  pending: "bg-pending",
  healthy: "bg-healthy",
  warning: "bg-warning",
  critical: "bg-critical",
  offline: "bg-offline",
};

export function statusLabel(status: ServerStatus): string {
  return LABELS[status];
}

interface StatusLampProps {
  status: ServerStatus;
  size?: "sm" | "md";
  withLabel?: boolean;
}

/** A status "LED". The colour is never the only signal: the label is always present,
 * visibly or for screen readers. */
export function StatusLamp({ status, size = "sm", withLabel = false }: StatusLampProps) {
  const dot = size === "md" ? "h-3 w-3" : "h-2.5 w-2.5";
  return (
    <span className="inline-flex items-center gap-2">
      <span
        aria-hidden="true"
        className={`${dot} shrink-0 rounded-full ${COLORS[status]} ${status === "critical" ? "lamp-alert" : ""} ${
          status === "pending" ? "opacity-70" : ""
        }`}
      />
      {withLabel ? <span>{LABELS[status]}</span> : <span className="sr-only">{LABELS[status]}</span>}
    </span>
  );
}
