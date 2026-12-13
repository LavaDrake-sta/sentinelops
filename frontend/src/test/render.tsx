import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import type { User, UserRole } from "../api/types";
import { AuthProvider } from "../auth/AuthContext";

export function testUser(role: UserRole = "admin"): User {
  return {
    id: "u-1",
    email: `${role}@example.com`,
    display_name: role === "admin" ? "Adi" : `A ${role}`,
    role,
    is_active: true,
    last_login_at: null,
    created_at: "2026-12-01T10:00:00Z",
  };
}

/** Renders a page inside a router, a fresh query client and a signed-in user (admin by
 * default), as main.tsx does. */
export function renderPage(
  ui: ReactElement,
  { path = "/", route = "/", role = "admin" }: { path?: string; route?: string; role?: UserRole } = {},
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider user={testUser(role)}>
        <MemoryRouter initialEntries={[route]}>
          <Routes>
            <Route path={path} element={ui} />
            <Route path="*" element={<p>other page</p>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

type Handler = (url: URL, init: RequestInit | undefined) => unknown;

/**
 * Stubs fetch with a table of "METHOD /api/path" → JSON body. Unknown routes answer 404,
 * so a test fails loudly when a component calls something it was not expected to.
 */
export function stubApi(routes: Record<string, unknown | Handler>) {
  const calls: { method: string; url: URL; body: unknown }[] = [];
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, "http://test");
    const method = init?.method ?? "GET";
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const route = routes[`${method} ${url.pathname}`];
    if (route === undefined) {
      return new Response(JSON.stringify({ error: { code: "not_found", message: "no route" } }), { status: 404 });
    }
    const body = typeof route === "function" ? (route as Handler)(url, init) : route;
    return new Response(JSON.stringify(body), { status: method === "POST" ? 201 : 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}
