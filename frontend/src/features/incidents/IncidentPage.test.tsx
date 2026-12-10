import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { incident } from "../../test/fixtures";
import { renderPage, stubApi } from "../../test/render";
import { IncidentPage, momentSentence } from "./IncidentPage";

afterEach(() => vi.unstubAllGlobals());

const page = { path: "/incidents/:incidentId", route: "/incidents/i1" };

describe("IncidentPage", () => {
  it("shows the server's state, heaviest processes and the logs around the moment", async () => {
    stubApi({ "GET /api/v1/incidents/i1": incident() });

    renderPage(<IncidentPage />, page);

    expect(await screen.findByRole("heading", { name: "web-1: CPU 97% (> 90% for 5 min)" })).toBeInTheDocument();
    expect(screen.getByText(/CPU 97% of 2 cores, load 3.90/)).toBeInTheDocument();
    expect(screen.getByText("python3")).toBeInTheDocument();
    expect(screen.getByText("worker timeout")).toBeInTheDocument();
    expect(screen.getAllByText("at the moment")).toHaveLength(1); // 10 s after; the 4 min-old line is not
    expect(screen.queryByRole("button", { name: "Delete incident" })).not.toBeInTheDocument();
  });

  it("requires a written review before it can be deleted", async () => {
    const calls = stubApi({
      "GET /api/v1/incidents/i1": incident(),
      "POST /api/v1/incidents/i1/review": incident({ status: "reviewed", review_note: "Backup job", reviewed_at: "2026-12-01T11:00:00Z" }),
    });
    renderPage(<IncidentPage />, page);

    const button = await screen.findByRole("button", { name: "Mark as reviewed" });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText("What happened, and what was done?"), "Backup job");
    await userEvent.click(button);

    await waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ note: "Backup job" }),
    );
  });

  it("offers a two-step delete once reviewed", async () => {
    const calls = stubApi({
      "GET /api/v1/incidents/i1": incident({ status: "reviewed", review_note: "Backup job", reviewed_at: "2026-12-01T11:00:00Z" }),
      "DELETE /api/v1/incidents/i1": null,
    });
    renderPage(<IncidentPage />, page);

    await userEvent.click(await screen.findByRole("button", { name: "Delete incident" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete for good" }));

    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("summarises the moment in one sentence", () => {
    expect(momentSentence(incident())).toBe("CPU 97% of 2 cores, load 3.90; memory 3.0 GB of 4.0 GB (75%); up 1 d 1 h.");
  });
});
