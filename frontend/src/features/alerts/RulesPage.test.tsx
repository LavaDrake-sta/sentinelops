import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { alertRule } from "../../test/fixtures";
import { renderPage, stubApi } from "../../test/render";
import { RulesPage } from "./RulesPage";

afterEach(() => vi.unstubAllGlobals());

const common = {
  "GET /api/v1/servers": { items: [], total: 0, limit: 200, offset: 0 },
  "GET /api/v1/server-groups": [],
};

describe("RulesPage", () => {
  it("lists rules with their condition and turns one off", async () => {
    const calls = stubApi({
      ...common,
      "GET /api/v1/alert-rules": [alertRule({ active_alerts: 2 })],
      "PATCH /api/v1/alert-rules/r1": alertRule({ enabled: false }),
    });

    renderPage(<RulesPage />, { path: "/alerts/rules", route: "/alerts/rules" });

    expect(await screen.findByText("CPU above 90% for 5 minutes")).toBeInTheDocument();
    expect(screen.getByText("CPU > 90% for 5 min. All servers.")).toBeInTheDocument();
    expect(screen.getByText("2 active")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("checkbox", { name: /Turn off CPU above 90%/ }));
    await waitFor(() => {
      const patch = calls.find((c) => c.method === "PATCH");
      expect(patch?.body).toEqual({ enabled: false });
    });
  });

  it("edits only what changed", async () => {
    const calls = stubApi({
      ...common,
      "GET /api/v1/alert-rules": [alertRule()],
      "PATCH /api/v1/alert-rules/r1": alertRule({ threshold: 80 }),
    });
    renderPage(<RulesPage />, { path: "/alerts/rules", route: "/alerts/rules" });

    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const threshold = screen.getByLabelText("Threshold");
    await userEvent.clear(threshold);
    await userEvent.type(threshold, "80");
    expect(screen.getByText("Fires when: CPU > 80% for 5 min.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ threshold: 80 }));
  });

  it("shows the API's validation message when a new rule is refused", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          return new Response(
            JSON.stringify({
              error: { code: "validation_error", message: "Request validation failed", details: [{ msg: "Value error, Threshold rules need a comparison and a threshold" }] },
            }),
            { status: 422 },
          );
        }
        const body = input.includes("alert-rules") ? [] : input.includes("server-groups") ? [] : { items: [], total: 0, limit: 200, offset: 0 };
        return new Response(JSON.stringify(body), { status: 200 });
      }),
    );
    renderPage(<RulesPage />, { path: "/alerts/rules", route: "/alerts/rules" });

    await userEvent.click(await screen.findByRole("button", { name: "New rule" }));
    await userEvent.type(screen.getByLabelText("Name"), "Load");
    await userEvent.click(screen.getByRole("button", { name: "Create rule" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Threshold rules need a comparison and a threshold");
  });
});
