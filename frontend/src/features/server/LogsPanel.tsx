import { useEffect, useState } from "react";

import { useLogs, type LogFilters } from "../../api/queries";
import type { LogLevel, LogSource } from "../../api/types";
import { formatTime } from "../../lib/format";

const LEVEL_OPTIONS: { value: LogLevel | null; label: string }[] = [
  { value: null, label: "Warnings and up" },
  { value: "error", label: "Errors and up" },
  { value: "critical", label: "Critical only" },
];

const SOURCE_OPTIONS: { value: LogSource | ""; label: string }[] = [
  { value: "", label: "All sources" },
  { value: "journald", label: "System journal" },
  { value: "file", label: "Log files" },
  { value: "agent", label: "Agent" },
];

const LEVEL_BAR: Record<LogLevel, string> = {
  warning: "bg-warning",
  error: "bg-critical",
  critical: "bg-critical",
};

/** Waits until typing pauses, so a search does not fire on every keystroke. */
function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

export function LogsPanel({ serverId }: { serverId: string }) {
  const [level, setLevel] = useState<LogLevel | null>(null);
  const [source, setSource] = useState<LogSource | "">("");
  const [search, setSearch] = useState("");
  const filters: LogFilters = { level, source: source || null, q: useDebounced(search) };
  const logs = useLogs(serverId, filters);
  const entries = logs.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section aria-label="Logs" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <div role="radiogroup" aria-label="Minimum level" className="inline-flex rounded-md border border-rule bg-surface p-0.5">
          {LEVEL_OPTIONS.map((option) => (
            <button
              key={option.label}
              type="button"
              role="radio"
              aria-checked={level === option.value}
              onClick={() => setLevel(option.value)}
              className={`rounded px-3 py-1.5 text-sm ${level === option.value ? "bg-ink text-paper" : "text-muted hover:text-ink"}`}
            >
              {option.label}
            </button>
          ))}
        </div>
        <label className="sr-only" htmlFor="log-source">Source</label>
        <select
          id="log-source"
          value={source}
          onChange={(e) => setSource(e.target.value as LogSource | "")}
          className="rounded-md border border-rule bg-surface px-3 py-2 text-sm"
        >
          {SOURCE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
        <label className="sr-only" htmlFor="log-search">Search logs</label>
        <input
          id="log-search"
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search messages"
          className="min-w-56 flex-1 rounded-md border border-rule bg-surface px-3 py-2 text-sm"
        />
      </div>

      {logs.isPending ? (
        <p className="text-muted">Loading logs…</p>
      ) : logs.isError ? (
        <p role="alert" className="text-critical">Could not load logs. Try again in a moment.</p>
      ) : entries.length === 0 ? (
        <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">
          {filters.q || level || source
            ? "No log lines match these filters."
            : "No warnings or errors from this server. Only warnings and errors are collected."}
        </p>
      ) : (
        <ol className="divide-y divide-rule overflow-hidden rounded-md border border-rule bg-surface">
          {entries.map((entry) => (
            <li key={entry.id} className="flex gap-3 px-4 py-2.5">
              <span aria-hidden="true" className={`w-1 shrink-0 rounded-full ${LEVEL_BAR[entry.level]}`} />
              <div className="flex min-w-0 flex-col gap-0.5">
                <div className="flex flex-wrap gap-x-3 text-xs text-muted">
                  <time dateTime={entry.logged_at}>{formatTime(entry.logged_at)}</time>
                  <span className={entry.level === "warning" ? "" : "font-bold text-critical"}>{entry.level}</span>
                  <span className="truncate">{entry.source_name}</span>
                </div>
                <p dir="auto" className="break-words whitespace-pre-wrap text-sm">{entry.message}</p>
              </div>
            </li>
          ))}
        </ol>
      )}

      {logs.hasNextPage && (
        <button
          type="button"
          onClick={() => void logs.fetchNextPage()}
          disabled={logs.isFetchingNextPage}
          className="self-start rounded-md border border-rule bg-surface px-4 py-2 text-sm hover:border-ink disabled:opacity-60"
        >
          {logs.isFetchingNextPage ? "Loading…" : "Load older lines"}
        </button>
      )}
    </section>
  );
}
