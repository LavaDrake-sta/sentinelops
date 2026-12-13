import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";

import { useFleetSummary } from "../api/queries";
import { HealthBadge } from "../features/system/HealthBadge";
import type { LiveState } from "../live/useLiveUpdates";

const navClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm transition-colors ${
    isActive ? "bg-ink text-paper" : "text-muted hover:text-ink"
  }`;

const LIVE_TEXT: Record<LiveState, string> = {
  connecting: "Connecting…",
  live: "Live",
  offline: "Live updates paused",
};

function AlertsLink() {
  const summary = useFleetSummary();
  const count = summary.data?.active_alerts ?? 0;
  return (
    <NavLink to="/alerts" className={navClass}>
      Alerts
      {count > 0 && (
        <span className="ml-1.5 rounded-full bg-critical px-1.5 py-0.5 text-xs font-bold text-white">
          {count}
          <span className="sr-only"> active</span>
        </span>
      )}
    </NavLink>
  );
}

function IncidentsLink() {
  const summary = useFleetSummary();
  const count = summary.data?.pending_incidents ?? 0;
  return (
    <NavLink to="/incidents" className={navClass}>
      Incidents
      {count > 0 && (
        <span className="ml-1.5 rounded-full bg-warning px-1.5 py-0.5 text-xs font-bold text-ink">
          {count}
          <span className="sr-only"> waiting for review</span>
        </span>
      )}
    </NavLink>
  );
}

export function Layout({ live, children }: { live: LiveState; children: ReactNode }) {
  return (
    <div className="min-h-screen">
      <header className="border-b border-rule bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-3 px-5 py-3">
          <NavLink to="/" className="flex items-center gap-2.5 font-bold tracking-tight">
            <svg aria-hidden="true" viewBox="0 0 20 20" className="h-5 w-5 text-ink">
              <circle cx="10" cy="10" r="8.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
              <circle cx="10" cy="10" r="3.5" className="fill-healthy" />
            </svg>
            SentinelOps
          </NavLink>
          <nav aria-label="Main" className="flex items-center gap-1">
            <NavLink to="/" end className={navClass}>
              Fleet
            </NavLink>
            <AlertsLink />
            <IncidentsLink />
            <NavLink to="/security" className={navClass}>
              Security
            </NavLink>
            <NavLink to="/servers/new" className={navClass}>
              Add server
            </NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-4 text-sm">
            <span className="text-muted" aria-live="polite">
              {LIVE_TEXT[live]}
            </span>
            <HealthBadge />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-5 py-8">{children}</main>
    </div>
  );
}
