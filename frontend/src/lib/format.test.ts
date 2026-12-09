import { formatAgo, formatBytes, formatPercent, formatRate, formatUptime } from "./format";

describe("format", () => {
  it("formats bytes with binary units", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(8 * 1024 ** 3)).toBe("8.0 GB");
    expect(formatBytes(null)).toBe("–");
  });

  it("formats rates and percents", () => {
    expect(formatRate(2048)).toBe("2.0 KB/s");
    expect(formatRate(undefined)).toBe("–");
    expect(formatPercent(42.6)).toBe("43%");
  });

  it("formats uptime at the coarsest useful unit", () => {
    expect(formatUptime(59)).toBe("0 min");
    expect(formatUptime(3_660)).toBe("1 h 1 min");
    expect(formatUptime(90_000)).toBe("1 d 1 h");
  });

  it("formats relative times and never goes negative", () => {
    const now = Date.parse("2026-12-01T12:00:00Z");
    expect(formatAgo("2026-12-01T11:59:50Z", now)).toBe("10 s ago");
    expect(formatAgo("2026-12-01T11:55:00Z", now)).toBe("5 min ago");
    expect(formatAgo("2026-12-01T12:00:05Z", now)).toBe("0 s ago");
    expect(formatAgo(null, now)).toBe("never");
  });
});
