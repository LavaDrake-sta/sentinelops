import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { RecoveryAction, RecoveryOverview } from "../../api/types";
import { server } from "../../test/fixtures";
import { renderPage, stubApi } from "../../test/render";
import { agentSentence, overviewSentence } from "./describe";
import { RecoveryTab } from "./RecoveryTab";

afterEach(() => vi.unstubAllGlobals());

const web1 = server({ id: "s1", name: "web-1" });
const URL_OVERVIEW = "GET /api/v1/servers/s1/recovery";

const catalog: RecoveryOverview["catalog"] = [
  { key: "health_check", description: "Read the state", min_role: "operator", requires_confirmation: false },
  { key: "restart_service", description: "Restart a unit", min_role: "operator", requires_confirmation: true },
];

function overview(partial: Partial<RecoveryOverview> = {}): RecoveryOverview {
  return {
    server_id: "s1",
    enabled: true,
    targets: [{ action_type: "restart_service", target: "nginx.service" }],
    agent_offers: { restart_service: ["nginx.service"], health_check: ["cron.service", "nginx.service"] },
    catalog,
    actions: [],
    ...partial,
  };
}

function action(partial: Partial<RecoveryAction> = {}): RecoveryAction {
  return {
    id: "a1",
    server_id: "s1",
    action_type: "restart_service",
    target: "nginx.service",
    status: "succeeded",
    requested_by_id: "u-1",
    requested_by: "operator@example.com",
    alert_id: null,
    requested_at: "2026-12-13T03:00:00Z",
    expires_at: "2026-12-13T03:05:00Z",
    dispatched_at: "2026-12-13T03:00:10Z",
    completed_at: "2026-12-13T03:00:12Z",
    exit_code: 0,
    output: "$ systemctl restart nginx.service\nexit code 0\nnginx.service is now active",
    ...partial,
  };
}

describe("sentences", () => {
  it("say what is allowed, and what the agent itself allows", () => {
    expect(overviewSentence("web-1", overview({ enabled: false }))).toBe("Recovery actions are off for web-1.");
    expect(overviewSentence("web-1", overview())).toBe("Operators may restart nginx.service on web-1.");
    expect(agentSentence(overview({ agent_offers: null }))).toMatch(/does not offer recovery actions/);
  });
});

describe("RecoveryTab", () => {
  it("asks before restarting, then sends a confirmed request", async () => {
    const calls = stubApi({
      [URL_OVERVIEW]: overview(),
      "POST /api/v1/servers/s1/recovery/actions": action({ status: "queued" }),
    });
    renderPage(<RecoveryTab server={web1} />, { role: "operator" });

    await userEvent.click(await screen.findByRole("button", { name: "Restart nginx.service" }));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveTextContent("Restart nginx.service on web-1?");
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0); // nothing sent yet

    await userEvent.click(within(dialog).getByRole("button", { name: "Restart nginx.service now" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      action_type: "restart_service",
      target: "nginx.service",
      confirm: true,
    });
    // Operators do not see the allowlist settings.
    expect(screen.queryByRole("heading", { name: "What this server allows" })).not.toBeInTheDocument();
  });

  it("can be called off at the confirmation step", async () => {
    const calls = stubApi({ [URL_OVERVIEW]: overview() });
    renderPage(<RecoveryTab server={web1} />, { role: "operator" });
    await userEvent.click(await screen.findByRole("button", { name: "Restart nginx.service" }));
    await userEvent.click(screen.getByRole("button", { name: "Keep it as it is" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0);
  });

  it("does not offer what the agent on the server does not allow", async () => {
    stubApi({ [URL_OVERVIEW]: overview({ agent_offers: { restart_service: [], health_check: [] } }) });
    renderPage(<RecoveryTab server={web1} />, { role: "operator" });
    expect(await screen.findByRole("button", { name: "Restart nginx.service" })).toBeDisabled();
  });

  it("shows a running action instead of its button, and lets a waiting one be cancelled", async () => {
    const calls = stubApi({
      [URL_OVERVIEW]: overview({ actions: [action({ status: "queued", exit_code: null, output: null, completed_at: null })] }),
      "POST /api/v1/recovery/actions/a1/cancel": action({ status: "cancelled" }),
    });
    renderPage(<RecoveryTab server={web1} />, { role: "operator" });
    expect(await screen.findByText("Restart nginx.service: waiting for the agent…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restart nginx.service" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(calls.some((c) => c.url.pathname === "/api/v1/recovery/actions/a1/cancel")).toBe(true));
  });

  it("lists what ran, with its output", async () => {
    stubApi({ [URL_OVERVIEW]: overview({ actions: [action(), action({ id: "a2", status: "failed", exit_code: 1, output: "Job failed" })] }) });
    renderPage(<RecoveryTab server={web1} />, { role: "viewer" });
    const table = await screen.findByRole("table");
    expect(within(table).getByText("Done")).toBeInTheDocument();
    expect(within(table).getByText("Failed")).toBeInTheDocument();
    expect(within(table).getByText("Exit code 1")).toBeInTheDocument();
    // Viewers can look, not run.
    expect(screen.queryByRole("button", { name: "Restart nginx.service" })).not.toBeInTheDocument();
    expect(screen.getByText(/Operators and admins can run these/)).toBeInTheDocument();
  });

  it("lets an admin turn recovery on and choose what may run", async () => {
    const calls = stubApi({
      [URL_OVERVIEW]: overview({ enabled: false, targets: [] }),
      "PUT /api/v1/servers/s1/recovery": overview(),
    });
    renderPage(<RecoveryTab server={web1} />, { role: "admin" });

    await userEvent.click(await screen.findByRole("checkbox", { name: "Allow recovery actions on this server" }));
    await userEvent.type(screen.getByRole("combobox", { name: "systemd unit" }), "nginx");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      enabled: true,
      targets: [{ action_type: "restart_service", target: "nginx.service" }],
    });
  });
});
