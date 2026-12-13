import { useState } from "react";

import { useServerSecurity } from "../../api/queries";
import { formatTime } from "../../lib/format";
import { serverSecuritySentence } from "./describe";
import { EventFeed } from "./EventFeed";
import { FilesTable, PortsTable, SessionsTable, SourcesTable } from "./SecurityTables";

export function SecurityTab({ serverId }: { serverId: string }) {
  const security = useServerSecurity(serverId);
  const [sourceIp, setSourceIp] = useState<string | null>(null);

  if (security.isPending) return <p className="text-muted">Loading security state…</p>;
  if (security.isError) return <p role="alert" className="text-critical">Could not load the security state.</p>;
  const s = security.data;
  if (!s.collected_at) {
    return (
      <p className="rounded-md border border-dashed border-rule bg-surface p-4 text-muted">
        No security data yet. It needs agent 0.4 or newer with the security module on.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <p className="text-lg">{serverSecuritySentence(s)}</p>
        <p className="text-sm text-muted">
          Compared with the first report on {s.baseline_at ? formatTime(s.baseline_at) : "–"}. Last report {formatTime(s.collected_at)}.
        </p>
      </div>
      <SessionsTable sessions={s.sessions} />
      <div className="grid gap-4 lg:grid-cols-2">
        <PortsTable listening={s.listening} recent={s.recent_ports} />
        <FilesTable files={s.files} recent={s.recent_files} />
      </div>
      {s.top_sources.length > 0 && <SourcesTable sources={s.top_sources} onPick={setSourceIp} />}
      <EventFeed serverId={serverId} sourceIp={sourceIp} onSourceIp={setSourceIp} />
    </div>
  );
}
