import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactElement } from "react";

import { HealthBadge } from "./HealthBadge";

function renderWithQueryClient(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("HealthBadge", () => {
  it("shows a checking state before the first response", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));

    renderWithQueryClient(<HealthBadge />);

    expect(screen.getByRole("status")).toHaveTextContent("Checking backend…");
  });

  it("shows ready when the backend and database are up", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(200, { status: "ready", checks: { database: "ok" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    renderWithQueryClient(<HealthBadge />);

    expect(await screen.findByText("All systems ready")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/ready", expect.anything());
  });

  it("shows degraded when the backend reports the database is down", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(503, { status: "not_ready", checks: { database: "error" } }),
      ),
    );

    renderWithQueryClient(<HealthBadge />);

    expect(await screen.findByText("Database unavailable")).toBeInTheDocument();
  });

  it("shows unreachable when the request itself fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    renderWithQueryClient(<HealthBadge />);

    expect(await screen.findByText("Backend unreachable")).toBeInTheDocument();
  });
});
