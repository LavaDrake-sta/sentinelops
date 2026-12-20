import { screen } from "@testing-library/react";

import { counts, server, summary } from "../../test/fixtures";
import { renderPage, stubApi } from "../../test/render";
import { FleetPage, fleetSentence } from "./FleetPage";

afterEach(() => vi.unstubAllGlobals());

describe("fleetSentence", () => {
  it("lists the worst states first and skips zero counts", () => {
    expect(fleetSentence(counts({ healthy: 2, offline: 1 }), 0)).toBe("3 servers: 1 offline, 2 healthy. No open alerts.");
  });

  it("handles singulars, pending servers and alerts", () => {
    expect(fleetSentence(counts({ pending: 1 }), 1)).toBe("1 server: 1 waiting for an agent. 1 open alert.");
  });

  it("says so when there are no servers", () => {
    expect(fleetSentence(counts(), 0)).toBe("No servers yet.");
  });
});

describe("FleetPage", () => {
  it("invites adding a server when the fleet is empty", async () => {
    stubApi({
      "GET /api/v1/fleet/summary": summary(),
      "GET /api/v1/servers": { items: [], total: 0, limit: 200, offset: 0 },
      "GET /api/v1/fleet/vitals": [],
    });

    renderPage(<FleetPage />);

    expect(await screen.findByText("No servers yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add a server" })).toHaveAttribute("href", "/servers/new");
  });

  it("groups servers into racks and flags a degraded group", async () => {
    const group = { id: "g1", name: "shop-web" };
    stubApi({
      "GET /api/v1/fleet/summary": summary({
        servers: counts({ healthy: 1, offline: 1, pending: 1 }),
        groups: [{ ...group, min_healthy_servers: 2, servers: counts({ healthy: 1, offline: 1 }), degraded: true }],
      }),
      "GET /api/v1/servers": {
        items: [
          server({ id: "a", name: "web-1", group, status: "healthy" }),
          server({ id: "b", name: "web-2", group, status: "offline" }),
          server({ id: "c", name: "db-1", status: "pending" }),
        ],
        total: 3,
        limit: 200,
        offset: 0,
      },
      "GET /api/v1/fleet/vitals": [
        { server_id: "a", collected_at: "2026-12-01T10:00:00Z", cpu_percent: 12, memory_percent: 40, disk_max_percent: 91 },
        { server_id: "b", collected_at: "2026-12-01T09:00:00Z", cpu_percent: 5, memory_percent: 30, disk_max_percent: 20 },
      ],
    });

    renderPage(<FleetPage />);

    expect(await screen.findByRole("heading", { name: "shop-web" })).toBeInTheDocument();
    expect(screen.getByText("1 of 2 up. Needs at least 2.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Not in a group" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /web-1/ })).toHaveAttribute("href", "/servers/a");
    expect(screen.getByText("91%")).toBeInTheDocument();
    expect(screen.getByText("Waiting for the agent's first report.")).toBeInTheDocument();
    expect(screen.getByText("Last report never. Values below are from then.")).toBeInTheDocument();
  });

  it("keeps 'Add server' within reach of admins once there are servers", async () => {
    // Regression: it left the top menu, and the Fleet page only offered it on an empty fleet.
    const oneServer = () =>
      stubApi({
        "GET /api/v1/fleet/summary": summary({ servers: counts({ healthy: 1 }) }),
        "GET /api/v1/servers": { items: [server({ id: "a", name: "web-1" })], total: 1, limit: 200, offset: 0 },
        "GET /api/v1/fleet/vitals": [],
      });

    oneServer();
    const { unmount } = renderPage(<FleetPage />, { role: "admin" });
    expect(await screen.findByRole("link", { name: "Add server" })).toHaveAttribute("href", "/servers/new");
    unmount();

    oneServer();
    renderPage(<FleetPage />, { role: "viewer" });
    expect(await screen.findByRole("link", { name: /web-1/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Add server" })).not.toBeInTheDocument();
  });

  it("explains a failed load", async () => {
    stubApi({});
    renderPage(<FleetPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load the fleet");
  });
});
