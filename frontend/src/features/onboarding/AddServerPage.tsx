import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { ApiError, apiPost } from "../../api/client";
import { keys, useGroups, useServer } from "../../api/queries";
import type { AgentToken, Environment, Server } from "../../api/types";
import { StatusLamp } from "../../components/StatusLamp";

interface Draft {
  name: string;
  groupId: string;
  environment: Environment;
}

/** Parses "role=web, zone=a" into a labels object; ignores fragments without "=". */
export function parseLabels(text: string): Record<string, string> {
  const labels: Record<string, string> = {};
  for (const part of text.split(",")) {
    const [key, ...rest] = part.split("=");
    const k = key?.trim();
    const v = rest.join("=").trim();
    if (k && v) labels[k] = v;
  }
  return labels;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 2000);
        });
      }}
      className="rounded-md bg-ink px-4 py-2 text-sm text-paper hover:bg-ink/85"
    >
      {copied ? "Copied" : "Copy command"}
    </button>
  );
}

/** Step 3: the page keeps polling the server until the agent's first report arrives. */
function WaitForAgent({ server }: { server: Server }) {
  const live = useServer(server.id, 3_000);
  const current = live.data ?? server;
  const arrived = current.agent?.last_seen_at != null;

  return (
    <section aria-label="Waiting for the agent" className="flex items-center gap-3 rounded-md border border-rule bg-surface p-4">
      <StatusLamp status={current.status} size="md" />
      {arrived ? (
        <p>
          {current.agent?.hostname ?? current.name} reported in.{" "}
          <Link to={`/servers/${current.id}`} className="font-bold underline">Open {current.name}</Link>
        </p>
      ) : (
        <p className="text-muted">Waiting for the agent's first report. This page updates by itself.</p>
      )}
    </section>
  );
}

export function AddServerPage() {
  const queryClient = useQueryClient();
  const groups = useGroups();
  const [draft, setDraft] = useState<Draft>({ name: "", groupId: "", environment: "production" });
  const [labels, setLabels] = useState("");
  const [created, setCreated] = useState<{ server: Server; token: AgentToken } | null>(null);

  const create = useMutation({
    mutationFn: async () => {
      const server = await apiPost<Server>("/v1/servers", {
        name: draft.name.trim(),
        group_id: draft.groupId || null,
        environment: draft.environment,
        labels: parseLabels(labels),
      });
      const token = await apiPost<AgentToken>(`/v1/servers/${server.id}/agent-token`);
      return { server, token };
    },
    onSuccess: (result) => {
      setCreated(result);
      void queryClient.invalidateQueries({ queryKey: keys.fleet });
    },
  });

  const error = create.error instanceof ApiError ? create.error.detail : create.error ? "Could not reach the backend." : null;

  return (
    <div className="flex max-w-3xl flex-col gap-8">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Add a server</h1>
        <p className="text-muted">
          Give the server a name here, then run one command on it. The agent installs itself, reports in, and the server
          appears in the fleet.
        </p>
      </div>

      <ol className="flex flex-col gap-8">
        <li className="flex flex-col gap-4">
          <h2 className="text-lg font-bold">1. Describe the server</h2>
          <form
            className="grid gap-4 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (!created) create.mutate();
            }}
          >
            <label className="flex flex-col gap-1 text-sm">
              Name
              <input
                required
                value={draft.name}
                disabled={!!created}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                placeholder="web-3"
                className="rounded-md border border-rule bg-surface px-3 py-2 text-base"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              Group
              <select
                value={draft.groupId}
                disabled={!!created}
                onChange={(e) => setDraft({ ...draft, groupId: e.target.value })}
                className="rounded-md border border-rule bg-surface px-3 py-2 text-base"
              >
                <option value="">No group</option>
                {groups.data?.map((g) => (
                  <option key={g.id} value={g.id}>{g.name}</option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-sm">
              Environment
              <select
                value={draft.environment}
                disabled={!!created}
                onChange={(e) => setDraft({ ...draft, environment: e.target.value as Environment })}
                className="rounded-md border border-rule bg-surface px-3 py-2 text-base"
              >
                <option value="production">Production</option>
                <option value="staging">Staging</option>
                <option value="development">Development</option>
              </select>
            </label>
            <label className="flex flex-col gap-1 text-sm">
              Labels (optional)
              <input
                value={labels}
                disabled={!!created}
                onChange={(e) => setLabels(e.target.value)}
                placeholder="role=web, zone=a"
                className="rounded-md border border-rule bg-surface px-3 py-2 text-base"
              />
            </label>
            {error && (
              <p role="alert" className="text-critical sm:col-span-2">{error}</p>
            )}
            {!created && (
              <button
                type="submit"
                disabled={create.isPending}
                className="justify-self-start rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85 disabled:opacity-60"
              >
                {create.isPending ? "Creating…" : "Create server"}
              </button>
            )}
          </form>
        </li>

        <li className={`flex flex-col gap-4 ${created ? "" : "opacity-50"}`}>
          <h2 className="text-lg font-bold">2. Run this on the server</h2>
          {created ? (
            <>
              <pre className="overflow-x-auto rounded-md bg-ink p-4 text-sm text-paper">
                <code>{created.token.install_command}</code>
              </pre>
              <div className="flex flex-wrap items-center gap-4">
                <CopyButton text={created.token.install_command} />
                <p className="text-sm text-muted">
                  The token in this command is shown only once. If you lose it, issue a new one from the server page.
                </p>
              </div>
            </>
          ) : (
            <p className="text-muted">The install command appears after you create the server.</p>
          )}
        </li>

        <li className={`flex flex-col gap-4 ${created ? "" : "opacity-50"}`}>
          <h2 className="text-lg font-bold">3. Wait for the first report</h2>
          {created ? <WaitForAgent server={created.server} /> : <p className="text-muted">Usually under a minute after the command finishes.</p>}
        </li>
      </ol>
    </div>
  );
}
