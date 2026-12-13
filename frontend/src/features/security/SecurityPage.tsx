import { useState } from "react";

import { useFleetSecurity } from "../../api/queries";
import type { FleetSecurity } from "../../api/types";
import { EventFeed } from "./EventFeed";
import { SessionsTable, SourcesTable } from "./SecurityTables";

/** "In the last 24 hours: 31 failed logins, 2 new ports, 1 changed file." */
export function fleetSecuritySentence(data: Pick<FleetSecurity, "counts" | "window_hours">): string {
  const c = data.counts;
  const failed = (c.login_failed ?? 0) + (c.invalid_user ?? 0);
  const files = (c.file_changed ?? 0) + (c.file_created ?? 0) + (c.file_removed ?? 0);
  const parts = [
    failed && `${failed} failed ${failed === 1 ? "login" : "logins"}`,
    c.port_opened && `${c.port_opened} new ${c.port_opened === 1 ? "port" : "ports"}`,
    files && `${files} changed ${files === 1 ? "file" : "files"}`,
    c.sudo_failed && `${c.sudo_failed} refused sudo`,
  ].filter(Boolean);
  const window = `In the last ${data.window_hours} hours`;
  return parts.length ? `${window}: ${parts.join(", ")}.` : `${window}: nothing that needs a look.`;
}

export function SecurityPage() {
  const fleet = useFleetSecurity();
  const [sourceIp, setSourceIp] = useState<string | null>(null);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Security</h1>
        {fleet.data && <p className="text-lg text-muted">{fleetSecuritySentence(fleet.data)}</p>}
        {fleet.isError && <p role="alert" className="text-critical">Could not load the security overview.</p>}
      </div>
      {fleet.data && (
        <>
          <SessionsTable sessions={fleet.data.sessions} showServer />
          <SourcesTable sources={fleet.data.top_sources} onPick={setSourceIp} showServers />
        </>
      )}
      <EventFeed sourceIp={sourceIp} onSourceIp={setSourceIp} />
    </div>
  );
}
