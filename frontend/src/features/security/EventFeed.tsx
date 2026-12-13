import { useState } from "react";
import { Link } from "react-router-dom";

import { useSecurityEvents } from "../../api/queries";
import { formatTime } from "../../lib/format";
import { ATTENTION, KIND_GROUPS, KIND_LABEL } from "./describe";

/** Security events, newest first, with kind and address filters and "load older". */
export function EventFeed({
  serverId = null,
  sourceIp,
  onSourceIp,
}: {
  serverId?: string | null;
  sourceIp: string | null;
  onSourceIp: (ip: string | null) => void;
}) {
  const [group, setGroup] = useState(0);
  const events = useSecurityEvents({ serverId, kinds: KIND_GROUPS[group]!.kinds, sourceIp });
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section aria-label="Security events" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="mr-2 text-lg font-bold">Events</h2>
        <div role="radiogroup" aria-label="Event type" className="inline-flex flex-wrap rounded-md border border-rule bg-surface p-0.5">
          {KIND_GROUPS.map((g, i) => (
            <button
              key={g.label}
              type="button"
              role="radio"
              aria-checked={group === i}
              onClick={() => setGroup(i)}
              className={`rounded px-3 py-1.5 text-sm ${group === i ? "bg-ink text-paper" : "text-muted hover:text-ink"}`}
            >
              {g.label}
            </button>
          ))}
        </div>
        {sourceIp && (
          <button type="button" onClick={() => onSourceIp(null)} className="rounded-full border border-rule bg-surface px-3 py-1 text-sm hover:border-ink">
            From {sourceIp} <span aria-hidden="true">×</span>
            <span className="sr-only"> (clear filter)</span>
          </button>
        )}
      </div>

      {events.isPending ? (
        <p className="text-muted">Loading events…</p>
      ) : events.isError ? (
        <p role="alert" className="text-critical">Could not load security events.</p>
      ) : items.length === 0 ? (
        <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">
          No events{sourceIp ? ` from ${sourceIp}` : ""} of this type.
        </p>
      ) : (
        <ol className="divide-y divide-rule overflow-hidden rounded-md border border-rule bg-surface">
          {items.map((e) => {
            const attention = ATTENTION.includes(e.kind);
            return (
              <li key={e.id} className="flex gap-3 px-4 py-2.5">
                <span aria-hidden="true" className={`w-1 shrink-0 rounded-full ${attention ? "bg-warning" : "bg-rule"}`} />
                <div className="flex min-w-0 flex-col gap-0.5">
                  <div className="flex flex-wrap gap-x-3 text-xs text-muted">
                    <time dateTime={e.occurred_at}>{formatTime(e.occurred_at)}</time>
                    <span className={attention ? "font-bold text-ink" : ""}>{KIND_LABEL[e.kind]}</span>
                    {!serverId && e.server_name && (
                      <Link to={`/servers/${e.server_id}?tab=security`} className="hover:underline">{e.server_name}</Link>
                    )}
                    {e.source_ip && (
                      <button type="button" onClick={() => onSourceIp(e.source_ip)} className="hover:underline">
                        {e.source_ip}
                      </button>
                    )}
                  </div>
                  <p dir="auto" className="break-words text-sm">{e.message}</p>
                </div>
              </li>
            );
          })}
        </ol>
      )}
      {events.hasNextPage && (
        <button
          type="button"
          onClick={() => void events.fetchNextPage()}
          disabled={events.isFetchingNextPage}
          className="self-start rounded-md border border-rule bg-surface px-4 py-2 text-sm hover:border-ink disabled:opacity-60"
        >
          {events.isFetchingNextPage ? "Loading…" : "Load older events"}
        </button>
      )}
    </section>
  );
}
