import type { SecurityEventKind } from "../../api/types";

export const KIND_LABEL: Record<SecurityEventKind, string> = {
  login_failed: "Failed login",
  invalid_user: "Unknown user",
  login_succeeded: "Login",
  sudo: "sudo",
  sudo_failed: "sudo refused",
  session_opened: "Session opened",
  session_closed: "Session closed",
  port_opened: "Port opened",
  port_closed: "Port closed",
  file_changed: "File changed",
  file_created: "File created",
  file_removed: "File removed",
};

/** Kinds that usually need a look; the rest is context. */
export const ATTENTION: SecurityEventKind[] = [
  "login_failed",
  "invalid_user",
  "sudo_failed",
  "port_opened",
  "file_changed",
  "file_created",
  "file_removed",
];

export const KIND_GROUPS: { label: string; kinds: SecurityEventKind[] }[] = [
  { label: "All", kinds: [] },
  { label: "Failed logins", kinds: ["login_failed", "invalid_user"] },
  { label: "Logins and sessions", kinds: ["login_succeeded", "session_opened", "session_closed"] },
  { label: "sudo", kinds: ["sudo", "sudo_failed"] },
  { label: "Ports", kinds: ["port_opened", "port_closed"] },
  { label: "Files", kinds: ["file_changed", "file_created", "file_removed"] },
];

/** "3 people logged in. 4 ports listening, 1 new today. 14 failed logins from 2 addresses." */
export function serverSecuritySentence(s: {
  sessions: unknown[];
  listening: { port: number }[];
  recent_ports: string[];
  recent_files: string[];
  failed_logins_24h: number;
  top_sources: unknown[];
}): string {
  const ports = new Set(s.listening.map((l) => l.port)).size;
  const people = s.sessions.length;
  const parts = [
    people === 0 ? "Nobody logged in." : `${people} ${people === 1 ? "session" : "sessions"} open.`,
    `${ports} ${ports === 1 ? "port" : "ports"} listening${s.recent_ports.length ? `, ${s.recent_ports.length} new in the last 24 hours` : ""}.`,
    s.failed_logins_24h === 0
      ? "No failed logins in the last 24 hours."
      : `${s.failed_logins_24h} failed ${s.failed_logins_24h === 1 ? "login" : "logins"} in the last 24 hours from ${s.top_sources.length} ${s.top_sources.length === 1 ? "address" : "addresses"}.`,
  ];
  if (s.recent_files.length) parts.push(`${s.recent_files.length} watched ${s.recent_files.length === 1 ? "file" : "files"} changed.`);
  return parts.join(" ");
}
