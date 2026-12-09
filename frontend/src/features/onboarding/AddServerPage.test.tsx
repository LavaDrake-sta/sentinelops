import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { server } from "../../test/fixtures";
import { renderPage, stubApi } from "../../test/render";
import { AddServerPage, parseLabels } from "./AddServerPage";

afterEach(() => vi.unstubAllGlobals());

describe("parseLabels", () => {
  it("parses key=value pairs and ignores junk", () => {
    expect(parseLabels("role=web, zone = a, junk, url=http://x?a=b")).toEqual({
      role: "web",
      zone: "a",
      url: "http://x?a=b",
    });
    expect(parseLabels("")).toEqual({});
  });
});

describe("AddServerPage", () => {
  it("creates the server, shows the install command, then reports the first contact", async () => {
    const created = server({ id: "new", name: "web-3", status: "pending" });
    let polls = 0;
    const calls = stubApi({
      "GET /api/v1/server-groups": [{ id: "g1", name: "shop-web", description: null, min_healthy_servers: 2, server_count: 2 }],
      "POST /api/v1/servers": created,
      "POST /api/v1/servers/new/agent-token": {
        token: "sk_agent_x",
        token_prefix: "sk_agent_x",
        install_command: "curl -fsSL https://ops.example/api/install.sh | sudo bash -s -- --token sk_agent_x",
      },
      "GET /api/v1/servers/new": () => {
        polls += 1;
        return polls < 2
          ? created
          : { ...created, status: "healthy", agent: { id: "ag", token_prefix: "sk_agent_x", hostname: "ip-10-0-1-5", agent_version: "0.2.0", platform: "Linux", platform_release: "6.1", last_seen_at: "2026-12-01T10:00:00Z" } };
      },
    });

    renderPage(<AddServerPage />);

    await userEvent.type(screen.getByLabelText("Name"), "web-3");
    await screen.findByRole("option", { name: "shop-web" });
    await userEvent.selectOptions(screen.getByLabelText("Group"), "g1");
    await userEvent.type(screen.getByLabelText("Labels (optional)"), "role=web");
    await userEvent.click(screen.getByRole("button", { name: "Create server" }));

    expect(await screen.findByText(/--token sk_agent_x/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST" && c.url.pathname === "/api/v1/servers")?.body).toEqual({
      name: "web-3",
      group_id: "g1",
      environment: "production",
      labels: { role: "web" },
    });
    expect(screen.getByLabelText("Name")).toBeDisabled();

    expect(await screen.findByText(/ip-10-0-1-5 reported in/, {}, { timeout: 5_000 })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open web-3" })).toHaveAttribute("href", "/servers/new");
  });

  it("shows the API's message when creation fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) =>
        input.endsWith("/server-groups")
          ? new Response("[]", { status: 200 })
          : new Response(JSON.stringify({ error: { code: "conflict", message: "A server named web-3 already exists." } }), { status: 409 }),
      ),
    );

    renderPage(<AddServerPage />);
    await userEvent.type(screen.getByLabelText("Name"), "web-3");
    await userEvent.click(screen.getByRole("button", { name: "Create server" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("A server named web-3 already exists.");
  });
});
