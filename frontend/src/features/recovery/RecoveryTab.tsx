import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, apiPost, apiPut } from "../../api/client";
import { keys, useRecovery } from "../../api/queries";
import type { RecoveryAction, RecoveryOverview, RecoveryTarget, Server } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { formatAgo, formatTime } from "../../lib/format";
import { actionLabel, agentOffers, agentSentence, isOpen, overviewSentence, STATUS_LABEL } from "./describe";

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    const message = (error.body as { error?: { message?: string } } | null)?.error?.message;
    if (message) return message;
  }
  return "Something went wrong. Try again.";
}

export function useRequestAction(serverId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { action_type: string; target: string; alert_id?: string; confirm: boolean }) =>
      apiPost<RecoveryAction>(`/v1/servers/${serverId}/recovery/actions`, body),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: keys.recovery(serverId) }),
  });
}

/**
 * One action button with its own confirmation step. Used on the Recovery tab and on a
 * server's alerts ("nginx.service is down" -> "Restart nginx.service").
 */
export function ActionButton({
  overview,
  serverName,
  target,
  alertId,
  compact = false,
}: {
  overview: RecoveryOverview;
  serverName: string;
  target: RecoveryTarget;
  alertId?: string;
  compact?: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  const request = useRequestAction(overview.server_id);
  const kind = overview.catalog.find((c) => c.key === target.action_type);
  const label = actionLabel(target.action_type, target.target);
  const open = overview.actions.find(
    (a) => isOpen(a) && a.action_type === target.action_type && a.target === target.target,
  );
  const offered = agentOffers(overview, target.action_type, target.target);

  if (open) {
    return <span className="text-sm text-muted">{label}: {STATUS_LABEL[open.status].toLowerCase()}…</span>;
  }

  const run = (confirm: boolean) =>
    request.mutate(
      { action_type: target.action_type, target: target.target, alert_id: alertId, confirm },
      { onSuccess: () => setConfirming(false) },
    );

  const button = "rounded-md border px-3 py-1.5 text-sm disabled:opacity-60";
  return (
    // Inside an alert row the confirmation takes its own line, below the alert.
    <div className={`flex flex-col items-start gap-2 ${confirming && compact ? "order-last basis-full" : ""}`}>
      {!confirming && (
        <button
          type="button"
          disabled={!offered || request.isPending}
          title={offered ? undefined : "The agent on the server does not allow this"}
          onClick={() => (kind?.requires_confirmation ? setConfirming(true) : run(false))}
          className={`${button} border-rule bg-surface hover:border-ink`}
        >
          {label}
        </button>
      )}
      {confirming && (
        <div
          role="alertdialog"
          aria-labelledby={`confirm-${target.action_type}-${target.target}`}
          className="flex max-w-xl flex-col gap-3 rounded-md border border-ink bg-surface p-3"
        >
          <p id={`confirm-${target.action_type}-${target.target}`} className="text-sm">
            <strong>{label} on {serverName}?</strong> Open connections to it will drop for a moment.
            This is recorded in the audit log under your name.
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              autoFocus
              disabled={request.isPending}
              onClick={() => run(true)}
              className={`${button} border-ink bg-ink text-white`}
            >
              {request.isPending ? "Sending…" : `${label} now`}
            </button>
            <button type="button" onClick={() => setConfirming(false)} className={`${button} border-rule`}>
              Keep it as it is
            </button>
          </div>
        </div>
      )}
      {request.isError && (
        <p role="alert" className="text-sm text-critical">{errorText(request.error)}</p>
      )}
    </div>
  );
}

function History({ overview }: { overview: RecoveryOverview }) {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const cancel = useMutation({
    mutationFn: (id: string) => apiPost<RecoveryAction>(`/v1/recovery/actions/${id}/cancel`),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: keys.recovery(overview.server_id) }),
  });

  if (overview.actions.length === 0) {
    return <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">Nothing has run on this server yet.</p>;
  }
  return (
    <div className="overflow-x-auto rounded-md border border-rule bg-surface">
      <table className="w-full text-sm">
        <caption className="sr-only">Recovery actions on this server, newest first</caption>
        <thead>
          <tr className="border-b border-rule text-left text-muted">
            {["Asked", "Action", "By", "Status", "Result"].map((h) => (
              <th key={h} scope="col" className="px-4 py-2 font-normal">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {overview.actions.map((a) => {
            const tone = a.status === "succeeded" ? "text-healthy" : a.status === "failed" || a.status === "expired" ? "text-critical" : "";
            return (
              <tr key={a.id} className="align-top">
                <td className="whitespace-nowrap px-4 py-2" title={formatTime(a.requested_at)}>{formatAgo(a.requested_at)}</td>
                <th scope="row" className="px-4 py-2 text-left font-bold">{actionLabel(a.action_type, a.target)}</th>
                <td className="px-4 py-2 text-muted">{a.requested_by ?? "–"}</td>
                <td className={`whitespace-nowrap px-4 py-2 ${tone}`}>
                  {STATUS_LABEL[a.status]}
                  {a.status === "queued" && can("operator") && (
                    <button
                      type="button"
                      onClick={() => cancel.mutate(a.id)}
                      disabled={cancel.isPending}
                      className="ml-3 text-ink underline underline-offset-2"
                    >
                      Cancel
                    </button>
                  )}
                </td>
                <td className="px-4 py-2">
                  {a.output ? (
                    <details>
                      <summary className="cursor-pointer text-muted">
                        {a.exit_code !== null ? `Exit code ${a.exit_code}` : "Details"}
                      </summary>
                      <pre className="mt-2 max-w-xl whitespace-pre-wrap break-words font-mono text-xs">{a.output}</pre>
                    </details>
                  ) : (
                    <span className="text-muted">–</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Settings({ overview }: { overview: RecoveryOverview }) {
  const queryClient = useQueryClient();
  const [enabled, setEnabled] = useState(overview.enabled);
  const [targets, setTargets] = useState<RecoveryTarget[]>(overview.targets);
  const [actionType, setActionType] = useState("restart_service");
  const [unit, setUnit] = useState("");
  const save = useMutation({
    mutationFn: () => apiPut<RecoveryOverview>(`/v1/servers/${overview.server_id}/recovery`, { enabled, targets }),
    onSuccess: (data) => queryClient.setQueryData(keys.recovery(overview.server_id), data),
  });
  const suggestions = overview.agent_offers
    ? actionType === "restart_service" ? overview.agent_offers.restart_service : overview.agent_offers.health_check
    : [];
  const dirty =
    enabled !== overview.enabled ||
    JSON.stringify([...targets].sort(byKey)) !== JSON.stringify([...overview.targets].sort(byKey));

  const add = (event: FormEvent) => {
    event.preventDefault();
    let name = unit.trim();
    if (!name) return;
    if (!/\.(service|socket|timer|mount|target|path)$/.test(name)) name = `${name}.service`;
    if (!targets.some((t) => t.action_type === actionType && t.target === name)) {
      setTargets([...targets, { action_type: actionType, target: name }]);
    }
    setUnit("");
  };

  return (
    <section aria-labelledby="recovery-settings" className="flex flex-col gap-4 rounded-md border border-rule bg-surface p-4">
      <div className="flex flex-col gap-1">
        <h3 id="recovery-settings" className="font-bold">What this server allows</h3>
        <p className="text-sm text-muted">
          Admins only. An action also has to be allowed by the agent on the server itself.
        </p>
      </div>
      <label className="flex items-center gap-3">
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} className="h-4 w-4" />
        Allow recovery actions on this server
      </label>
      {targets.length > 0 && (
        <ul aria-label="Allowed actions" className="flex flex-wrap gap-2">
          {targets.map((t) => (
            <li key={`${t.action_type}:${t.target}`} className="flex items-center gap-2 rounded border border-rule px-2 py-1 text-sm">
              {actionLabel(t.action_type, t.target)}
              {!agentOffers(overview, t.action_type, t.target) && <span className="text-warning">(agent does not allow)</span>}
              <button
                type="button"
                aria-label={`Remove ${actionLabel(t.action_type, t.target)}`}
                onClick={() => setTargets(targets.filter((x) => x !== t))}
                className="text-muted hover:text-ink"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={add} className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1 text-sm">
          Action
          <select value={actionType} onChange={(e) => setActionType(e.target.value)} className="rounded-md border border-rule bg-surface px-2 py-1.5">
            {overview.catalog.map((c) => (
              <option key={c.key} value={c.key}>{c.key === "restart_service" ? "Restart a service" : c.key === "health_check" ? "Check a service (read-only)" : c.key}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          systemd unit
          <input
            value={unit}
            onChange={(e) => setUnit(e.target.value)}
            list="recovery-unit-suggestions"
            placeholder="nginx.service"
            pattern="[A-Za-z0-9:_.@\\][A-Za-z0-9:_.@\\-]*"
            className="rounded-md border border-rule bg-surface px-2 py-1.5"
          />
          <datalist id="recovery-unit-suggestions">
            {suggestions.map((s) => <option key={s} value={s} />)}
          </datalist>
        </label>
        <button type="submit" className="rounded-md border border-rule px-3 py-1.5 text-sm hover:border-ink">Add</button>
      </form>
      <div className="flex items-center gap-3">
        <button
          type="button"
          disabled={!dirty || save.isPending}
          onClick={() => save.mutate()}
          className="rounded-md bg-ink px-4 py-2 text-sm text-white disabled:opacity-50"
        >
          {save.isPending ? "Saving…" : "Save"}
        </button>
        {save.isSuccess && !dirty && <span className="text-sm text-muted">Saved</span>}
        {save.isError && <p role="alert" className="text-sm text-critical">{errorText(save.error)}</p>}
      </div>
    </section>
  );
}

function byKey(a: RecoveryTarget, b: RecoveryTarget): number {
  return `${a.action_type}:${a.target}`.localeCompare(`${b.action_type}:${b.target}`);
}

export function RecoveryTab({ server }: { server: Server }) {
  const recovery = useRecovery(server.id);
  const { can } = useAuth();

  if (recovery.isPending) return <p className="text-muted">Loading recovery actions…</p>;
  if (recovery.isError) return <p role="alert" className="text-critical">Could not load recovery actions.</p>;
  const o = recovery.data;
  const runnable = o.enabled ? o.targets : [];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <p className="text-lg">{overviewSentence(server.name, o)}</p>
        <p className="text-sm text-muted">{agentSentence(o)}</p>
      </div>

      {runnable.length > 0 && (
        <section aria-labelledby="recovery-run" className="flex flex-col gap-3">
          <h3 id="recovery-run" className="font-bold">Run</h3>
          {can("operator") ? (
            <div className="flex flex-wrap items-start gap-3">
              {runnable.map((t) => (
                <ActionButton key={`${t.action_type}:${t.target}`} overview={o} serverName={server.name} target={t} />
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted">Operators and admins can run these. You can see what ran below.</p>
          )}
        </section>
      )}

      {can("admin") && <Settings key={JSON.stringify([o.enabled, o.targets])} overview={o} />}

      <section aria-labelledby="recovery-history" className="flex flex-col gap-3">
        <h3 id="recovery-history" className="font-bold">History</h3>
        <History overview={o} />
      </section>
    </div>
  );
}
