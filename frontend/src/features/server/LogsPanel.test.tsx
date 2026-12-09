import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { logEntry } from "../../test/fixtures";
import { renderPage, stubApi } from "../../test/render";
import { LogsPanel } from "./LogsPanel";

afterEach(() => vi.unstubAllGlobals());

const PATH = "GET /api/v1/servers/s1/logs";

describe("LogsPanel", () => {
  it("shows log lines, including Hebrew text, and loads older pages", async () => {
    const calls = stubApi({
      [PATH]: (url: URL) =>
        url.searchParams.get("cursor") === "page-2"
          ? { items: [logEntry({ id: 4, message: "older line" })], next_cursor: null }
          : { items: [logEntry({ id: 5, message: "שגיאה בחיבור למסד" })], next_cursor: "page-2" },
    });

    renderPage(<LogsPanel serverId="s1" />);

    expect(await screen.findByText("שגיאה בחיבור למסד")).toHaveAttribute("dir", "auto");
    await userEvent.click(screen.getByRole("button", { name: "Load older lines" }));
    expect(await screen.findByText("older line")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load older lines" })).not.toBeInTheDocument();
    expect(calls.filter((c) => c.url.pathname.endsWith("/logs"))).toHaveLength(2);
  });

  it("sends the chosen filters to the API", async () => {
    const calls = stubApi({ [PATH]: { items: [], next_cursor: null } });

    renderPage(<LogsPanel serverId="s1" />);
    await screen.findByText(/No warnings or errors/);

    await userEvent.click(screen.getByRole("radio", { name: "Errors and up" }));
    await userEvent.selectOptions(screen.getByLabelText("Source"), "file");
    await userEvent.type(screen.getByLabelText("Search logs"), "timeout");

    await waitFor(() => {
      const last = calls.at(-1)!.url.searchParams;
      expect(last.get("level")).toBe("error");
      expect(last.get("source")).toBe("file");
      expect(last.get("q")).toBe("timeout");
    });
    expect(await screen.findByText("No log lines match these filters.")).toBeInTheDocument();
  });
});
