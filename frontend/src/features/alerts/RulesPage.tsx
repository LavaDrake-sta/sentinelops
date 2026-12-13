import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { ApiError, apiDelete, apiPatch, apiPost } from "../../api/client";
import { keys, useAlertRules, useGroups, useServers } from "../../api/queries";
import { useAuth } from "../../auth/AuthContext";
import type { AlertMetric, AlertRule, AlertRuleInput, Comparison, DetectionMethod, Severity } from "../../api/types";
import {
  FILTER_HINT,
  METRIC_LABEL,
  NEEDS_THRESHOLD,
  SUPPORTS_ANOMALY,
  describeCondition,
  describeScope,
} from "./describe";

const NEW_RULE: AlertRuleInput = {
  name: "",
  description: null,
  metric: "cpu_percent",
  detection: "threshold",
  comparison: "gt",
  threshold: 90,
  sensitivity: 4,
  duration_seconds: 300,
  cooldown_seconds: 300,
  severity: "warning",
  server_id: null,
  group_id: null,
  resource_filter: null,
  enabled: true,
};

function errorText(error: unknown): string | null {
  if (!error) return null;
  if (error instanceof ApiError) {
    const details = (error.body as { error?: { details?: unknown } } | null)?.error?.details;
    if (Array.isArray(details) && details.length > 0) {
      return details.map((d: { msg?: string }) => d.msg?.replace(/^Value error, /, "")).join(" ");
    }
    return error.detail;
  }
  return "Could not reach the backend.";
}

function useRuleMutations() {
  const queryClient = useQueryClient();
  const settle = () => {
    void queryClient.invalidateQueries({ queryKey: keys.alerts });
    void queryClient.invalidateQueries({ queryKey: keys.fleet });
  };
  return {
    create: useMutation({ mutationFn: (rule: AlertRuleInput) => apiPost<AlertRule>("/v1/alert-rules", rule), onSettled: settle }),
    update: useMutation({
      mutationFn: ({ id, changes }: { id: string; changes: Partial<AlertRuleInput> }) =>
        apiPatch<AlertRule>(`/v1/alert-rules/${id}`, changes),
      onSettled: settle,
    }),
    remove: useMutation({ mutationFn: (id: string) => apiDelete(`/v1/alert-rules/${id}`), onSettled: settle }),
  };
}

function durationLabel(metric: AlertMetric, anomaly: boolean): string {
  if (metric === "error_log_rate" || metric === "failed_logins") return "Counted over (minutes)";
  if (metric === "new_listening_port" || metric === "sensitive_file_changed") return "Keep the alert open for (minutes)";
  return anomaly ? "Over (minutes)" : "For at least (minutes)";
}

const field = "rounded-md border border-rule bg-surface px-3 py-2 text-base";

function RuleForm({
  initial,
  isNew,
  onSubmit,
  onCancel,
  pending,
  error,
}: {
  initial: AlertRuleInput;
  isNew: boolean;
  onSubmit: (rule: AlertRuleInput) => void;
  onCancel: () => void;
  pending: boolean;
  error: string | null;
}) {
  const [rule, setRule] = useState(initial);
  const groups = useGroups();
  const servers = useServers();
  const set = <K extends keyof AlertRuleInput>(key: K, value: AlertRuleInput[K]) => setRule((r) => ({ ...r, [key]: value }));
  const anomaly = rule.detection === "anomaly";
  const numeric = NEEDS_THRESHOLD.includes(rule.metric);
  const percent = !["error_log_rate", "failed_logins"].includes(rule.metric);
  const filter = FILTER_HINT[rule.metric];
  const scope = rule.server_id ? `server:${rule.server_id}` : rule.group_id ? `group:${rule.group_id}` : "all";

  return (
    <form
      className="grid gap-4 rounded-md border border-rule bg-paper/60 p-4 sm:grid-cols-2 lg:grid-cols-3"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(rule);
      }}
    >
      <label className="flex flex-col gap-1 text-sm sm:col-span-2 lg:col-span-3">
        Name
        <input required value={rule.name} onChange={(e) => set("name", e.target.value)} className={field} />
      </label>

      {isNew && (
        <>
          <label className="flex flex-col gap-1 text-sm">
            What to watch
            <select
              value={rule.metric}
              onChange={(e) => {
                const metric = e.target.value as AlertMetric;
                setRule((r) => ({
                  ...r,
                  metric,
                  detection: SUPPORTS_ANOMALY.includes(metric) ? r.detection : "threshold",
                  threshold: metric === "error_log_rate" ? 20 : r.threshold,
                }));
              }}
              className={field}
            >
              {(Object.keys(METRIC_LABEL) as AlertMetric[]).map((m) => (
                <option key={m} value={m}>{METRIC_LABEL[m]}</option>
              ))}
            </select>
          </label>
          {SUPPORTS_ANOMALY.includes(rule.metric) && (
            <label className="flex flex-col gap-1 text-sm">
              Detection
              <select value={rule.detection} onChange={(e) => set("detection", e.target.value as DetectionMethod)} className={field}>
                <option value="threshold">Fixed limit</option>
                <option value="anomaly">Unusual for this server</option>
              </select>
            </label>
          )}
          <label className="flex flex-col gap-1 text-sm">
            Applies to
            <select
              value={scope}
              onChange={(e) => {
                const [kind, id] = e.target.value.split(":");
                setRule((r) => ({ ...r, server_id: kind === "server" ? id! : null, group_id: kind === "group" ? id! : null }));
              }}
              className={field}
            >
              <option value="all">All servers</option>
              {groups.data?.map((g) => <option key={g.id} value={`group:${g.id}`}>Group {g.name}</option>)}
              {servers.data?.items.map((s) => <option key={s.id} value={`server:${s.id}`}>{s.name}</option>)}
            </select>
          </label>
        </>
      )}

      {numeric && !anomaly && (
        <div className="flex flex-col gap-1 text-sm">
          <span id="limit-label">Limit</span>
          <div className="flex gap-2" role="group" aria-labelledby="limit-label">
            <select aria-label="Comparison" value={rule.comparison ?? "gt"} onChange={(e) => set("comparison", e.target.value as Comparison)} className={field}>
              <option value="gt">above</option>
              <option value="gte">at least</option>
              <option value="lt">below</option>
              <option value="lte">at most</option>
            </select>
            <input
              aria-label="Threshold"
              type="number"
              step="any"
              required
              value={rule.threshold ?? ""}
              onChange={(e) => set("threshold", e.target.value === "" ? null : Number(e.target.value))}
              className={`${field} w-24`}
            />
            <span className="self-center text-muted">{percent ? "%" : rule.metric === "failed_logins" ? "failures" : "lines"}</span>
          </div>
        </div>
      )}

      {anomaly && (
        <label className="flex flex-col gap-1 text-sm">
          Sensitivity (higher = fewer alerts)
          <input type="number" min={1} max={20} step={0.5} required value={rule.sensitivity ?? 4} onChange={(e) => set("sensitivity", Number(e.target.value))} className={field} />
        </label>
      )}

      {rule.metric !== "heartbeat" && (
        <label className="flex flex-col gap-1 text-sm">
          {durationLabel(rule.metric, anomaly)}
          <input
            type="number"
            min={0}
            step={0.5}
            value={rule.duration_seconds / 60}
            onChange={(e) => set("duration_seconds", Math.round(Number(e.target.value) * 60))}
            className={field}
          />
        </label>
      )}

      {filter && (
        <label className="flex flex-col gap-1 text-sm">
          Only {filter.label} matching (optional)
          <input
            value={rule.resource_filter ?? ""}
            onChange={(e) => set("resource_filter", e.target.value || null)}
            placeholder={filter.placeholder}
            className={field}
          />
        </label>
      )}

      <label className="flex flex-col gap-1 text-sm">
        Severity
        <select value={rule.severity} onChange={(e) => set("severity", e.target.value as Severity)} className={field}>
          <option value="warning">Warning</option>
          <option value="critical">Critical</option>
        </select>
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Quiet period after it clears (minutes)
        <input
          type="number"
          min={0}
          value={rule.cooldown_seconds / 60}
          onChange={(e) => set("cooldown_seconds", Math.round(Number(e.target.value) * 60))}
          className={field}
        />
      </label>

      <p className="text-sm text-muted sm:col-span-2 lg:col-span-3">Fires when: {describeCondition(rule)}.</p>
      {error && <p role="alert" className="text-critical sm:col-span-2 lg:col-span-3">{error}</p>}
      <div className="flex gap-2 sm:col-span-2 lg:col-span-3">
        <button type="submit" disabled={pending} className="rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85 disabled:opacity-60">
          {pending ? "Saving…" : isNew ? "Create rule" : "Save changes"}
        </button>
        <button type="button" onClick={onCancel} className="rounded-md border border-rule bg-surface px-4 py-2 hover:border-ink">
          Cancel
        </button>
      </div>
    </form>
  );
}

function changedFields(before: AlertRule, after: AlertRuleInput): Partial<AlertRuleInput> {
  const editable = ["name", "comparison", "threshold", "sensitivity", "duration_seconds", "cooldown_seconds", "severity", "resource_filter"] as const;
  const changes: Partial<AlertRuleInput> = {};
  for (const key of editable) {
    if (before[key] !== after[key]) (changes as Record<string, unknown>)[key] = after[key];
  }
  return changes;
}

export function RulesPage() {
  const rules = useAlertRules();
  const servers = useServers();
  const groups = useGroups();
  const { create, update, remove } = useRuleMutations();
  const { can } = useAuth();
  const admin = can("admin");
  const [editing, setEditing] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);

  const list = rules.data ?? [];
  const enabled = list.filter((r) => r.enabled).length;

  return (
    <div className="flex flex-col gap-6">
      <Link to="/alerts" className="self-start text-sm text-muted hover:text-ink">Alerts</Link>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <h1 className="text-3xl font-bold tracking-tight">Alert rules</h1>
          {rules.data && (
            <p className="text-lg text-muted">
              {enabled} of {list.length} rules on. Rules are checked every 30 seconds.
            </p>
          )}
        </div>
        {admin && editing !== "new" && (
          <button type="button" onClick={() => setEditing("new")} className="rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85">
            New rule
          </button>
        )}
      </div>

      {editing === "new" && (
        <RuleForm
          initial={NEW_RULE}
          isNew
          pending={create.isPending}
          error={errorText(create.error)}
          onCancel={() => setEditing(null)}
          onSubmit={(rule) => create.mutate(rule, { onSuccess: () => setEditing(null) })}
        />
      )}

      {rules.isPending ? (
        <p className="text-muted">Loading rules…</p>
      ) : rules.isError ? (
        <p role="alert" className="text-critical">Could not load alert rules.</p>
      ) : list.length === 0 ? (
        <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">
          No rules. Create one, or restart the backend to restore the default rules.
        </p>
      ) : (
        <ul className="divide-y divide-rule overflow-hidden rounded-md border border-rule bg-surface">
          {list.map((rule) => (
            <li key={rule.id} className="flex flex-col gap-3 px-4 py-3">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={rule.enabled}
                    disabled={!admin}
                    onChange={(e) => update.mutate({ id: rule.id, changes: { enabled: e.target.checked } })}
                    className="h-4 w-4 accent-ink"
                  />
                  <span className="sr-only">{rule.enabled ? "Turn off" : "Turn on"} {rule.name}</span>
                </label>
                <div className={`flex min-w-0 flex-1 flex-col ${rule.enabled ? "" : "opacity-55"}`}>
                  <span className="font-bold">{rule.name}</span>
                  <span className="text-sm text-muted">
                    {describeCondition(rule)}. {describeScope(rule, servers.data?.items, groups.data)}.
                  </span>
                </div>
                <span className={`text-sm ${rule.severity === "critical" ? "text-critical" : "text-warning"}`}>
                  {rule.severity === "critical" ? "Critical" : "Warning"}
                </span>
                <span className="w-20 text-right text-sm text-muted">
                  {rule.active_alerts ? `${rule.active_alerts} active` : ""}
                </span>
                {admin && (
                  <button type="button" onClick={() => setEditing(editing === rule.id ? null : rule.id)} className="text-sm underline-offset-2 hover:underline">
                    Edit
                  </button>
                )}
                {!admin ? null : confirmDelete === rule.id ? (
                  <button type="button" onClick={() => remove.mutate(rule.id)} className="text-sm font-bold text-critical">
                    Confirm delete
                  </button>
                ) : (
                  <button type="button" onClick={() => setConfirmDelete(rule.id)} className="text-sm text-muted hover:text-critical">
                    Delete
                  </button>
                )}
              </div>
              {editing === rule.id && (
                <RuleForm
                  initial={rule}
                  isNew={false}
                  pending={update.isPending}
                  error={errorText(update.error)}
                  onCancel={() => setEditing(null)}
                  onSubmit={(next) =>
                    update.mutate({ id: rule.id, changes: changedFields(rule, next) }, { onSuccess: () => setEditing(null) })
                  }
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
