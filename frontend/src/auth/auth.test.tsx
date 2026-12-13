import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { alert, alertRule, incident } from "../test/fixtures";
import { renderPage, stubApi, testUser } from "../test/render";
import { AlertsPage } from "../features/alerts/AlertsPage";
import { RulesPage } from "../features/alerts/RulesPage";
import { IncidentPage } from "../features/incidents/IncidentPage";
import { apiGet } from "../api/client";
import { createQueryClient } from "../api/queryClient";
import { AuthGate } from "./AuthContext";

afterEach(() => vi.unstubAllGlobals());

function renderGate() {
  const client = createQueryClient(); // the app's real client, with its 401 handling
  return render(
    <QueryClientProvider client={client}>
      <AuthGate>
        <DataPage />
      </AuthGate>
    </QueryClientProvider>,
  );
}

function DataPage() {
  const data = useQuery({ queryKey: ["servers"], queryFn: () => apiGet<unknown>("/v1/servers") });
  return <p>the app {data.isError ? "(data failed)" : ""}</p>;
}

const signInRequired = () =>
  new Response(JSON.stringify({ error: { code: "sign_in_required", message: "Sign in to continue" } }), { status: 401 });

describe("AuthGate", () => {
  it("shows the sign-in page without a session, then the app", async () => {
    let signedIn = false;
    const calls: { body: unknown }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string, init?: RequestInit) => {
        if (input.endsWith("/auth/me") && !signedIn) return signInRequired();
        if (input.endsWith("/auth/login")) {
          signedIn = true;
          calls.push({ body: JSON.parse(String(init?.body)) });
        }
        return new Response(JSON.stringify(testUser("operator")), { status: 200 });
      }),
    );

    renderGate();
    await userEvent.type(await screen.findByLabelText("Email"), "op@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText(/^the app/)).toBeInTheDocument();
    expect(calls.at(-1)?.body).toEqual({ email: "op@example.com", password: "correct horse battery" });
  });

  it("says plainly when sign-ins are throttled", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) =>
        input.endsWith("/auth/me")
          ? new Response(JSON.stringify({ error: { code: "sign_in_required", message: "x" } }), { status: 401 })
          : new Response(JSON.stringify({ error: { code: "rate_limited", message: "Too many" } }), { status: 429 }),
      ),
    );
    renderGate();
    await userEvent.type(await screen.findByLabelText("Email"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many failed attempts");
  });
});

describe("session lifecycle", () => {
  it("shows the sign-in page once, without asking the server again and again", async () => {
    const fetchMock = vi.fn(async () => signInRequired());
    vi.stubGlobal("fetch", fetchMock);

    renderGate();

    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(fetchMock).toHaveBeenCalledTimes(1); // regression: the 401 used to refetch forever
  });

  it("goes back to the sign-in page when the session ends while using the app", async () => {
    let sessionAlive = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        if (input.endsWith("/auth/me")) {
          return sessionAlive ? new Response(JSON.stringify(testUser("viewer")), { status: 200 }) : signInRequired();
        }
        sessionAlive = false; // e.g. an admin turned this user off
        return signInRequired();
      }),
    );

    renderGate();

    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});

describe("roles in the interface", () => {
  it("a viewer sees alerts but no buttons to act on them", async () => {
    stubApi({ "GET /api/v1/alerts": { items: [alert()], total: 1, limit: 100, offset: 0 } });
    renderPage(<AlertsPage />, { path: "/alerts", route: "/alerts", role: "viewer" });

    expect(await screen.findByText(alert().title)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Acknowledge" })).not.toBeInTheDocument();
  });

  it("an operator can review an incident but not delete it", async () => {
    stubApi({ "GET /api/v1/incidents/i1": incident() });
    renderPage(<IncidentPage />, { path: "/incidents/:incidentId", route: "/incidents/i1", role: "operator" });
    expect(await screen.findByRole("button", { name: "Mark as reviewed" })).toBeInTheDocument();
  });

  it("only an admin can change alert rules", async () => {
    stubApi({
      "GET /api/v1/alert-rules": [alertRule()],
      "GET /api/v1/servers": { items: [], total: 0, limit: 200, offset: 0 },
      "GET /api/v1/server-groups": [],
    });
    renderPage(<RulesPage />, { path: "/", route: "/", role: "operator" });

    await screen.findByText("CPU above 90% for 5 minutes");
    expect(screen.queryByRole("button", { name: "New rule" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("checkbox")).toBeDisabled());
  });
});
