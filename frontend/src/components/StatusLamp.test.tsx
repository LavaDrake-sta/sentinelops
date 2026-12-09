import { render, screen } from "@testing-library/react";

import { StatusLamp, statusLabel } from "./StatusLamp";

describe("StatusLamp", () => {
  it("gives every status a readable label", () => {
    for (const s of ["pending", "healthy", "warning", "critical", "offline"] as const) {
      expect(statusLabel(s)).not.toBe("");
    }
    expect(statusLabel("pending")).toBe("Waiting for agent");
  });

  it("names the status for screen readers, not only by colour", () => {
    render(<StatusLamp status="critical" />);
    expect(screen.getByText(statusLabel("critical"))).toBeInTheDocument();
  });
});
