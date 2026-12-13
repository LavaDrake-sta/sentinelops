import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { AgentDetail, AgentPage as AgentPageData, AgentRow } from "../../api/types";
import { renderPage, stubApi } from "../../test/render";
import { AgentPage } from "./AgentPage";
import { AgentsPage } from "./AgentsPage";
import { fleetAgentsSentence, reportingShort, watchingShort } from "./describe";

afterEach(() => vi.unstubAllGlobals());

function row(partial: Partial<AgentRow> = {}): AgentRow {
  return {
    server_id: "s1",
    server_name: "web-1",
    group_name: "shop-web",
    environment: "production",
    server_status: "healthy",
    health: "ok",
    agent_version: "0.6.0",
    hostname: "web-1.internal",
    last_ip: "10.0.1.12",
    last_seen_at: new Date(Date.now() - 4_000).toISOString(),
    interval_seconds: 15,
    reporting: { window_minutes: 15, received: 60, expected: 60 },
    delivery: { buffered_snapshots: 0, dropped_snapshots: 0, buffered_logs: 0, dropped_logs: 0 },
    watching: { services: 2, processes: 1, log_sources: 2, watched_files: 6 },
    issues: [],
    ...partial,
  };
}

const summary: AgentPageData["summary"] = {
  total: 40,
  ok: 37,
  needs_attention: 2,
  not_reporting: 1,
  no_agent: 0,
  newest_version: "0.6.0",
};

describe("sentences", () => {
  it("summarise a fleet and a row", () => {
    expect(fleetAgentsSentence(summary)).toBe("40 servers: 37 fine, 2 need attention, 1 not reporting.");
    expect(reportingShort(row({ reporting: { window_minutes: 15, received: 38, expected: 60 } }))).toBe("38 of 60");
    expect(reportingShort(row({ agent_version: null }))).toBe("–");
    expect(watchingShort(row())).toBe("2 services, 1 process, 2 log sources, 6 files");
    expect(watchingShort(row({ watching: null }))).toBe("Not reported (agent before 0.6)");
  });
});

describe("AgentsPage", () => {
  it("starts with only what needs attention, and can show everything", async () => {
    const calls = stubApi({
      "GET /api/v1/agents": (url: URL) => ({
        summary,
        total: url.searchParams.get("view") === "all" ? 40 : 1,
        items:
          url.searchParams.get("view") === "all"
            ? [row(), row({ server_id: "s2", server_name: "web-2" })]
            : [
                row({
                  server_id: "s3",
                  server_name: "web-3",
                  server_status: "offline",
                  health: "critical",
                  issues: [
                    { kind: "not_reporting", level: "critical", text: "Not reporting since 3 min ago" },
                    { kind: "data_lost", level: "warning", text: "Lost 12 snapshots while the API was out of reach (since it started)" },
                  ],
                }),
              ],
      }),
    });
    renderPage(<AgentsPage />);

    expect(await screen.findByText("Not reporting since 3 min ago")).toBeInTheDocument();
    expect(screen.getByText(/40 servers: 37 fine/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Needs attention (2)" })).toHaveAttribute("aria-pressed", "true");
    expect(calls[0]!.url.searchParams.get("view")).toBe("attention");
    expect(screen.queryByRole("button", { name: /^Show \d+ more/ })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "All (40)" }));
    expect(await screen.findByRole("link", { name: /web-2/ })).toHaveAttribute("href", "/agents/s2");
    expect(screen.getByRole("button", { name: "Show 38 more of 40" })).toBeInTheDocument();
  });

  it("says so when nothing needs a look", async () => {
    stubApi({ "GET /api/v1/agents": { summary: { ...summary, needs_attention: 0 }, total: 0, items: [] } });
    renderPage(<AgentsPage />);
    expect(await screen.findByText("Every agent is reporting and nothing needs a look.")).toBeInTheDocument();
  });

  it("searches on the server side", async () => {
    const calls = stubApi({ "GET /api/v1/agents": { summary, total: 0, items: [] } });
    renderPage(<AgentsPage />);
    await userEvent.type(await screen.findByRole("searchbox", { name: "Find a server" }), "db");
    await waitFor(() => expect(calls.some((c) => c.url.searchParams.get("q") === "db")).toBe(true));
  });
});

const detail: AgentDetail = {
  row: row({
    server_status: "critical",
    health: "critical",
    issues: [{ kind: "alerts", level: "critical", text: "web-1 nginx.service: service is down" }],
  }),
  machine_id: "4f1c0a",
  platform: "Linux",
  platform_release: "6.8.0",
  boot_time: "2026-12-01T00:00:00Z",
  enrolled_at: "2026-12-10T00:00:00Z",
  last_report_at: new Date().toISOString(),
  journald: true,
  auth_events: true,
  security: true,
  log_files: ["/var/log/nginx/error.log"],
  services: [
    { name: "nginx.service", state: "failed", ok: false },
    { name: "cron.service", state: "active", ok: true },
  ],
  processes: [{ name: "nginx", running: false, instances: 0 }],
  watched_files: [
    { path: "/etc/passwd", status: "ok", last_change_at: null },
    { path: "/root/.ssh/authorized_keys", status: "ok", last_change_at: new Date(Date.now() - 3_600_000).toISOString() },
  ],
  restart_allowed: ["nginx.service"],
  collector_errors: [],
  alerts: [],
  security_events: [],
  pending_incidents: [],
};

describe("AgentPage", () => {
  it("shows what the agent found and what it watches, item by item", async () => {
    stubApi({ "GET /api/v1/agents/s1": detail });
    renderPage(<AgentPage />, { path: "/agents/:serverId", route: "/agents/s1" });

    expect(await screen.findByRole("heading", { name: "web-1" })).toBeInTheDocument();
    expect(screen.getByText(/Reports every 15 s\. 60 of 60 reports arrived in the last 15 minutes\./)).toBeInTheDocument();
    expect(screen.getByText("web-1 nginx.service: service is down")).toBeInTheDocument();

    const services = screen.getByRole("region", { name: "Services" });
    expect(within(services).getByText("failed")).toBeInTheDocument();
    expect(within(services).getByText("active")).toBeInTheDocument();
    const files = screen.getByRole("region", { name: "Sensitive files" });
    expect(within(files).getByText(/changed 1 h ago|changed 60 min ago/)).toBeInTheDocument();
    expect(screen.getByText("System journal (journald)")).toBeInTheDocument();
    expect(screen.getByText("nginx.service", { selector: "dd" })).toBeInTheDocument(); // may restart
  });
});
