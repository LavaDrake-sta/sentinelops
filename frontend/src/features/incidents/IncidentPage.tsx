import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ApiError, apiDelete, apiPost } from "../../api/client";
import { keys, useIncident } from "../../api/queries";
import { useAuth } from "../../auth/AuthContext";
import type { Incident, IncidentLogLine } from "../../api/types";
import { formatBytes, formatRate, formatTime, formatUptime } from "../../lib/format";
import { KIND_LABEL } from "../security/describe";
import { SessionsTable } from "../security/SecurityTables";
import { DisksTable, ProcessesTable, ServicesTable, TopProcessesTable } from "../server/ResourceTables";

// Log lines this close to the event are highlighted as "at that moment".
const MOMENT_MS = 30_000;

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col">
      <dt className="text-xs text-muted">{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export function momentSentence(incident: Pick<Incident, "context">): string | null {
  const { cpu, memory, uptime_seconds } = incident.context;
  if (!cpu || !memory) return null;
  const load = cpu.load_1m !== null ? `, load ${cpu.load_1m.toFixed(2)}` : "";
  return (
    `CPU ${Math.round(cpu.percent)}% of ${cpu.core_count} cores${load}; ` +
    `memory ${formatBytes(memory.used_bytes)} of ${formatBytes(memory.total_bytes)} (${Math.round(memory.percent)}%); ` +
    `up ${formatUptime(uptime_seconds)}.`
  );
}

function Logs({ lines, at, complete }: { lines: IncidentLogLine[]; at: string; complete: boolean }) {
  const t = new Date(at).getTime();
  return (
    <section aria-label="Log lines around the event" className="flex flex-col gap-2">
      <h2 className="text-lg font-bold">Log lines around it</h2>
      <p className="text-sm text-muted">
        Warnings and errors from 5 minutes before to 2 minutes after.
        {!complete && " Lines from just after the event may still be added."}
      </p>
      {lines.length === 0 ? (
        <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">No warnings or errors in that window.</p>
      ) : (
        <ol className="divide-y divide-rule overflow-hidden rounded-md border border-rule bg-surface">
          {lines.map((line, i) => {
            const near = Math.abs(new Date(line.logged_at).getTime() - t) <= MOMENT_MS;
            return (
              <li key={i} className={`flex gap-3 px-4 py-2.5 ${near ? "bg-warning/10" : ""}`}>
                <span aria-hidden="true" className={`w-1 shrink-0 rounded-full ${line.level === "warning" ? "bg-warning" : "bg-critical"}`} />
                <div className="flex min-w-0 flex-col gap-0.5">
                  <div className="flex flex-wrap gap-x-3 text-xs text-muted">
                    <time dateTime={line.logged_at}>{formatTime(line.logged_at)}</time>
                    <span className={line.level === "warning" ? "" : "font-bold text-critical"}>{line.level}</span>
                    <span className="truncate">{line.source_name}</span>
                    {near && <span className="font-bold text-ink">at the moment</span>}
                  </div>
                  <p dir="auto" className="break-words whitespace-pre-wrap text-sm">{line.message}</p>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

function Review({ incident }: { incident: Incident }) {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [note, setNote] = useState("");
  const [confirming, setConfirming] = useState(false);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: keys.alerts });
    void queryClient.invalidateQueries({ queryKey: keys.fleet });
  };
  const review = useMutation({
    mutationFn: () => apiPost<Incident>(`/v1/incidents/${incident.id}/review`, { note }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => apiDelete(`/v1/incidents/${incident.id}`),
    onSuccess: () => {
      refresh();
      navigate("/incidents");
    },
  });
  const error = review.error ?? remove.error;

  if (incident.status === "reviewed") {
    return (
      <section aria-label="Review" className="flex flex-col gap-3 rounded-md border border-rule bg-surface p-4">
        <h2 className="text-lg font-bold">Reviewed {incident.reviewed_at && formatTime(incident.reviewed_at)}</h2>
        <p dir="auto" className="whitespace-pre-wrap">{incident.review_note}</p>
        <div className="flex flex-wrap items-center gap-3">
          {!can("admin") ? null : confirming ? (
            <>
              <button type="button" onClick={() => remove.mutate()} disabled={remove.isPending} className="rounded-md bg-critical px-4 py-2 text-white disabled:opacity-60">
                {remove.isPending ? "Deleting…" : "Delete for good"}
              </button>
              <button type="button" onClick={() => setConfirming(false)} className="text-sm underline">Keep it</button>
            </>
          ) : (
            <button type="button" onClick={() => setConfirming(true)} className="rounded-md border border-rule px-4 py-2 text-sm hover:border-critical hover:text-critical">
              Delete incident
            </button>
          )}
        </div>
        {error && <p role="alert" className="text-critical">{error instanceof ApiError ? error.detail : "Could not reach the backend."}</p>}
      </section>
    );
  }

  return (
    <section aria-label="Review" className="flex flex-col gap-3 rounded-md border-2 border-warning bg-surface p-4">
      <h2 className="text-lg font-bold">Waiting for review</h2>
      <p className="text-sm text-muted">
        This incident stays pinned until someone looks at it and writes what happened. After that it can be deleted.
      </p>
      {!can("operator") ? (
        <p className="text-sm">An operator or admin reviews incidents. You can read everything here.</p>
      ) : (
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          review.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-sm">
          What happened, and what was done?
          <textarea
            required
            minLength={3}
            rows={3}
            dir="auto"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="A nightly backup ran during business hours. Moved it to 02:00."
            className="rounded-md border border-rule bg-surface px-3 py-2 text-base"
          />
        </label>
        <button type="submit" disabled={review.isPending || note.trim().length < 3} className="self-start rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85 disabled:opacity-60">
          {review.isPending ? "Saving…" : "Mark as reviewed"}
        </button>
      </form>
      )}
      {error && <p role="alert" className="text-critical">{error instanceof ApiError ? error.detail : "Could not reach the backend."}</p>}
    </section>
  );
}

export function IncidentPage() {
  const { incidentId = "" } = useParams();
  const query = useIncident(incidentId);

  if (query.isPending) return <p className="text-muted">Loading incident…</p>;
  if (query.isError) {
    return (
      <div className="flex flex-col gap-3">
        <p role="alert">This incident does not exist, or it was deleted after review.</p>
        <Link to="/incidents" className="underline">Back to incidents</Link>
      </div>
    );
  }

  const incident = query.data;
  const ctx = incident.context;
  const moment = momentSentence(incident);
  const unit = incident.metric === "error_log_rate" ? "" : "%";

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-4">
        <Link to="/incidents" className="self-start text-sm text-muted hover:text-ink">Incidents</Link>
        <h1 className="text-3xl font-bold tracking-tight">{incident.title}</h1>
        <dl className="grid grid-cols-2 gap-x-8 gap-y-3 text-sm sm:grid-cols-3 lg:grid-cols-5">
          <Fact term="When">{formatTime(incident.occurred_at)}</Fact>
          <Fact term="Server">
            {incident.server_id ? <Link to={`/servers/${incident.server_id}`} className="underline">{incident.server_name}</Link> : `${incident.server_name} (deleted)`}
          </Fact>
          <Fact term="Severity">
            <span className={incident.severity === "critical" ? "text-critical" : "text-warning"}>
              {incident.severity === "critical" ? "Critical" : "Warning"}
            </span>
          </Fact>
          <Fact term="Rule">{incident.rule_name ?? "Built-in"}</Fact>
          <Fact term="Value at the time">
            {incident.trigger_value !== null ? `${Math.round(incident.trigger_value)}${unit}` : "–"}
            {incident.threshold !== null && <span className="text-muted"> (limit {incident.threshold}{unit})</span>}
          </Fact>
        </dl>
      </div>

      <Review incident={incident} />

      <section aria-label="State at that moment" className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <h2 className="text-lg font-bold">The server at that moment</h2>
          <p className="text-muted">
            {moment ?? "The agent had not reported CPU and memory."}
            {incident.snapshot_at && ` Taken from the report at ${formatTime(incident.snapshot_at)}.`}
          </p>
        </div>
        <TopProcessesTable processes={ctx.top_processes ?? []} caption="Heaviest processes at that moment" />
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="lg:col-span-2">
            <DisksTable disks={ctx.disks ?? []} />
          </div>
          <ServicesTable services={ctx.services ?? []} />
          <ProcessesTable processes={ctx.processes ?? []} />
        </div>
        {(ctx.network ?? []).length > 0 && (
          <p className="text-sm text-muted">
            Network:{" "}
            {ctx.network
              .map((n) => `${n.interface} sent ${formatRate(n.bytes_sent_per_sec)}, received ${formatRate(n.bytes_recv_per_sec)}`)
              .join("; ")}
            .
          </p>
        )}
      </section>

      {ctx.security && (
        <section aria-label="Security at that moment" className="flex flex-col gap-4">
          <div className="flex flex-col gap-1">
            <h2 className="text-lg font-bold">Security at that moment</h2>
            <p className="text-muted">
              {ctx.security.events.length
                ? `${ctx.security.events.length} security ${ctx.security.events.length === 1 ? "event" : "events"} in the 15 minutes before.`
                : "No security events in the 15 minutes before."}
            </p>
          </div>
          <SessionsTable sessions={ctx.security.sessions} />
          {ctx.security.events.length > 0 && (
            <ol className="divide-y divide-rule overflow-hidden rounded-md border border-rule bg-surface">
              {ctx.security.events.map((e, i) => (
                <li key={i} className="flex flex-col gap-0.5 px-4 py-2.5">
                  <span className="flex flex-wrap gap-x-3 text-xs text-muted">
                    <time dateTime={e.occurred_at}>{formatTime(e.occurred_at)}</time>
                    <span className="font-bold text-ink">{KIND_LABEL[e.kind]}</span>
                    {e.source_ip && <span>{e.source_ip}</span>}
                  </span>
                  <span dir="auto" className="text-sm">{e.message}</span>
                </li>
              ))}
            </ol>
          )}
        </section>
      )}

      <Logs lines={incident.logs} at={incident.occurred_at} complete={incident.logs_complete} />
    </div>
  );
}
