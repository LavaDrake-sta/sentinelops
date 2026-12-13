import { Link } from "react-router-dom";

import type { ListeningSocket, LoginSession, SourceAddress, WatchedFile } from "../../api/types";
import { formatAgo, formatTime } from "../../lib/format";

function Table({ caption, head, children, empty }: { caption: string; head: string[]; children: React.ReactNode; empty: string | null }) {
  return (
    <div className="overflow-x-auto rounded-md border border-rule bg-surface">
      <table className="w-full text-sm">
        <caption className="px-4 pt-3 pb-2 text-left font-bold">{caption}</caption>
        <thead>
          <tr className="border-y border-rule text-left text-muted">
            {head.map((h) => (
              <th key={h} scope="col" className="px-4 py-2 font-normal">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">{children}</tbody>
      </table>
      {empty && <p className="px-4 py-3 text-sm text-muted">{empty}</p>}
    </div>
  );
}

const NEW = <span className="ml-2 rounded bg-warning/15 px-1.5 py-0.5 text-xs font-bold text-ink">new</span>;

export function SessionsTable({ sessions, showServer = false }: { sessions: LoginSession[]; showServer?: boolean }) {
  return (
    <Table
      caption="Logged in now"
      head={[...(showServer ? ["Server"] : []), "User", "From", "Terminal", "Since"]}
      empty={sessions.length ? null : "Nobody is logged in."}
    >
      {sessions.map((s) => (
        <tr key={`${s.server_id ?? ""}${s.user}${s.terminal}${s.started_at}`}>
          {showServer && (
            <td className="px-4 py-2">
              {s.server_id ? <Link to={`/servers/${s.server_id}?tab=security`} className="hover:underline">{s.server_name}</Link> : "–"}
            </td>
          )}
          <th scope="row" className="px-4 py-2 text-left font-bold">{s.user}</th>
          <td className="px-4 py-2">{s.host ?? "local"}</td>
          <td className="px-4 py-2 text-muted">{s.terminal ?? "–"}</td>
          <td className="px-4 py-2">{formatAgo(s.started_at)}</td>
        </tr>
      ))}
    </Table>
  );
}

export function PortsTable({ listening, recent }: { listening: ListeningSocket[]; recent: string[] }) {
  // One row per port: IPv4 and IPv6 listeners on the same port are the same service.
  const byPort = new Map<number, ListeningSocket[]>();
  for (const s of listening) byPort.set(s.port, [...(byPort.get(s.port) ?? []), s]);
  const ports = [...byPort.entries()].sort((a, b) => a[0] - b[0]);
  return (
    <Table caption="Listening ports" head={["Port", "Addresses", "Process"]} empty={ports.length ? null : "Nothing is listening."}>
      {ports.map(([port, sockets]) => (
        <tr key={port}>
          <th scope="row" className="px-4 py-2 text-left font-bold">
            {port}
            {recent.includes(`tcp/${port}`) && NEW}
          </th>
          <td className="px-4 py-2 text-muted">{sockets.map((s) => s.address).join(", ")}</td>
          <td className="px-4 py-2">{sockets.find((s) => s.process)?.process ?? <span className="text-muted">not visible to the agent</span>}</td>
        </tr>
      ))}
    </Table>
  );
}

const FILE_STATUS: Record<WatchedFile["status"], string> = {
  ok: "Watched",
  missing: "Does not exist",
  unreadable: "Cannot be read by the agent",
};

export function FilesTable({ files, recent }: { files: WatchedFile[]; recent: string[] }) {
  return (
    <Table caption="Watched files" head={["Path", "State", "Last modified"]} empty={files.length ? null : "No files are watched on this server."}>
      {files.map((f) => (
        <tr key={f.path}>
          <th scope="row" className="px-4 py-2 text-left font-normal">
            <span className="font-bold">{f.path}</span>
            {recent.includes(f.path) && <span className="ml-2 rounded bg-critical/10 px-1.5 py-0.5 text-xs font-bold text-critical">changed</span>}
          </th>
          <td className={`px-4 py-2 ${f.status === "ok" ? "text-muted" : ""}`}>{FILE_STATUS[f.status]}</td>
          <td className="px-4 py-2 text-muted">{f.modified_at ? formatTime(f.modified_at) : "–"}</td>
        </tr>
      ))}
    </Table>
  );
}

export function SourcesTable({ sources, onPick, showServers = false }: { sources: SourceAddress[]; onPick: (ip: string) => void; showServers?: boolean }) {
  return (
    <Table
      caption="Addresses with failed logins (24 h)"
      head={["Address", "Failures", ...(showServers ? ["Servers"] : []), "Users tried", "Last attempt"]}
      empty={sources.length ? null : "No failed logins."}
    >
      {sources.map((s) => (
        <tr key={s.source_ip}>
          <th scope="row" className="px-4 py-2 text-left">
            <button type="button" onClick={() => onPick(s.source_ip)} className="font-bold hover:underline">{s.source_ip}</button>
          </th>
          <td className="px-4 py-2">{s.failures}</td>
          {showServers && <td className="px-4 py-2">{s.servers}</td>}
          <td className="px-4 py-2 text-muted">{s.users_tried.join(", ") || "–"}</td>
          <td className="px-4 py-2">{formatAgo(s.last_seen)}</td>
        </tr>
      ))}
    </Table>
  );
}
