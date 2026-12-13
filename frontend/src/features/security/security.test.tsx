import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { SecurityEvent, ServerSecurity } from "../../api/types";
import { renderPage, stubApi } from "../../test/render";
import { serverSecuritySentence } from "./describe";
import { SecurityPage, fleetSecuritySentence } from "./SecurityPage";
import { SecurityTab } from "./SecurityTab";

afterEach(() => vi.unstubAllGlobals());

const overview: ServerSecurity = {
  collected_at: "2026-12-01T10:00:00Z",
  baseline_at: "2026-11-30T10:00:00Z",
  sessions: [{ user: "ec2-user", terminal: "pts/0", host: "198.51.100.4", started_at: "2026-12-01T09:50:00Z" }],
  listening: [
    { protocol: "tcp", address: "0.0.0.0", port: 22, pid: null, process: null },
    { protocol: "tcp6", address: "::", port: 22, pid: null, process: null },
    { protocol: "tcp", address: "0.0.0.0", port: 4444, pid: 77, process: "nc" },
  ],
  files: [
    { path: "/home/adi/.ssh/authorized_keys", status: "ok", sha256: "a".repeat(64), size_bytes: 80, modified_at: "2026-12-01T09:59:00Z" },
    { path: "/etc/shadow", status: "unreadable", sha256: null, size_bytes: null, modified_at: null },
  ],
  recent_ports: ["tcp/4444"],
  recent_files: ["/home/adi/.ssh/authorized_keys"],
  failed_logins_24h: 14,
  top_sources: [{ source_ip: "203.0.113.7", failures: 14, servers: 1, users_tried: ["admin", "root"], last_seen: "2026-12-01T09:58:00Z" }],
};

const event = (partial: Partial<SecurityEvent>): SecurityEvent => ({
  id: 1,
  server_id: "s1",
  server_name: "web-1",
  occurred_at: "2026-12-01T09:58:00Z",
  kind: "login_failed",
  user_name: "root",
  source_ip: "203.0.113.7",
  resource: null,
  message: "Failed password for root from 203.0.113.7 port 40000 ssh2",
  detail: {},
  ...partial,
});

describe("sentences", () => {
  it("summarise a server and the fleet", () => {
    expect(serverSecuritySentence(overview)).toBe(
      "1 session open. 2 ports listening, 1 new in the last 24 hours. 14 failed logins in the last 24 hours from 1 address. 1 watched file changed.",
    );
    expect(fleetSecuritySentence({ window_hours: 24, counts: { login_failed: 30, invalid_user: 1, port_opened: 2, file_changed: 1 } })).toBe(
      "In the last 24 hours: 31 failed logins, 2 new ports, 1 changed file.",
    );
    expect(fleetSecuritySentence({ window_hours: 24, counts: {} })).toBe("In the last 24 hours: nothing that needs a look.");
  });
});

describe("SecurityTab", () => {
  it("shows sessions, ports (IPv4 and IPv6 as one), files and lets an address filter the events", async () => {
    const calls = stubApi({
      "GET /api/v1/servers/s1/security": overview,
      "GET /api/v1/security/events": { items: [event({})], next_cursor: null },
    });
    renderPage(<SecurityTab serverId="s1" />, { path: "/", route: "/" });

    expect(await screen.findByText("ec2-user")).toBeInTheDocument();
    expect(screen.getByText("nc")).toBeInTheDocument();
    expect(screen.getByText("0.0.0.0, ::")).toBeInTheDocument();
    expect(screen.getByText("new")).toBeInTheDocument();
    expect(screen.getByText("changed")).toBeInTheDocument();
    expect(screen.getByText("Cannot be read by the agent")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "203.0.113.7" }));
    await waitFor(() => expect(calls.at(-1)!.url.searchParams.get("source_ip")).toBe("203.0.113.7"));
    expect(calls.at(-1)!.url.searchParams.get("server_id")).toBe("s1");
  });

  it("explains when the agent is too old to report security", async () => {
    stubApi({ "GET /api/v1/servers/s1/security": { ...overview, collected_at: null } });
    renderPage(<SecurityTab serverId="s1" />, { path: "/", route: "/" });
    expect(await screen.findByText(/needs agent 0.4 or newer/)).toBeInTheDocument();
  });
});

describe("SecurityPage", () => {
  it("filters the fleet feed by event type", async () => {
    const calls = stubApi({
      "GET /api/v1/security/summary": { window_hours: 24, counts: { login_failed: 1 }, top_sources: [], sessions: [] },
      "GET /api/v1/security/events": { items: [event({ kind: "port_opened", source_ip: null, message: "Started listening on 0.0.0.0:4444 by nc" })], next_cursor: null },
    });
    renderPage(<SecurityPage />, { path: "/", route: "/" });

    expect(await screen.findByText("Started listening on 0.0.0.0:4444 by nc")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Ports" }));
    await waitFor(() => expect(calls.at(-1)!.url.searchParams.getAll("kind")).toEqual(["port_opened", "port_closed"]));
  });
});
