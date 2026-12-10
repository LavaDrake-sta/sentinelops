import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { alert } from "../../test/fixtures";
import { renderPage, stubApi } from "../../test/render";
import { AlertsPage, alertsSentence } from "./AlertsPage";

afterEach(() => vi.unstubAllGlobals());

describe("alertsSentence", () => {
  it("summarises severity and acknowledgement", () => {
    expect(alertsSentence([])).toBe("No active alerts.");
    expect(alertsSentence([alert(), alert({ id: "a2", severity: "warning", status: "acknowledged" })])).toBe(
      "2 active alerts: 1 critical, 1 warning. 1 acknowledged.",
    );
  });
});

describe("AlertsPage", () => {
  it("lists active alerts and acknowledges one", async () => {
    const calls = stubApi({
      "GET /api/v1/alerts": { items: [alert()], total: 1, limit: 100, offset: 0 },
      "POST /api/v1/alerts/a1/acknowledge": alert({ status: "acknowledged" }),
    });

    renderPage(<AlertsPage />, { path: "/alerts", route: "/alerts" });

    expect(await screen.findByText("web-1: CPU 95% (> 90% for 5 min)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "web-1" })).toHaveAttribute("href", "/servers/s1");
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.url.pathname === "/api/v1/alerts/a1/acknowledge")).toBe(true),
    );
  });

  it("shows resolved history without action buttons", async () => {
    const calls = stubApi({
      "GET /api/v1/alerts": {
        items: [alert({ status: "resolved", resolved_at: "2026-12-01T10:05:00Z" })],
        total: 1,
        limit: 100,
        offset: 0,
      },
    });

    renderPage(<AlertsPage />, { path: "/alerts", route: "/alerts?view=history" });

    expect(await screen.findByText(/^Resolved /)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Resolve" })).not.toBeInTheDocument();
    expect(calls[0]!.url.searchParams.get("state")).toBe("resolved");
  });

  it("has a calm empty state", async () => {
    stubApi({ "GET /api/v1/alerts": { items: [], total: 0, limit: 100, offset: 0 } });
    renderPage(<AlertsPage />, { path: "/alerts", route: "/alerts" });
    expect(await screen.findByText("No active alerts. Every rule is quiet.")).toBeInTheDocument();
  });
});
