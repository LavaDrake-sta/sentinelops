import { alertRule, server } from "../../test/fixtures";
import { thresholdsFor } from "./ServerPage";
import { breach } from "./MetricChart";

describe("breach", () => {
  const limits = [
    { value: 85, comparison: "gt" as const, severity: "warning" as const },
    { value: 95, comparison: "gt" as const, severity: "critical" as const },
  ];

  it("reports the worst limit a value crosses", () => {
    expect(breach(50, limits)).toBeNull();
    expect(breach(90, limits)).toBe("warning");
    expect(breach(99, limits)).toBe("critical");
    expect(breach(85, limits)).toBeNull(); // "above 85" is strict
  });
});

describe("thresholdsFor", () => {
  it("keeps enabled fixed-limit rules that apply to this server and metric", () => {
    const web = server({ id: "s1", group: { id: "g1", name: "shop" } });
    const rules = [
      alertRule({ id: "1", threshold: 90 }), // all servers
      alertRule({ id: "2", threshold: 70, group_id: "g1", severity: "warning" }), // its group
      alertRule({ id: "3", threshold: 50, server_id: "other" }), // another server
      alertRule({ id: "4", threshold: 60, enabled: false }),
      alertRule({ id: "5", detection: "anomaly", threshold: null, comparison: "gt", sensitivity: 4 }),
      alertRule({ id: "6", metric: "disk_percent", threshold: 85 }),
      alertRule({ id: "7", threshold: 90 }), // duplicate of 1
    ];

    expect(thresholdsFor(rules, web, "cpu_percent")).toEqual([
      { value: 90, comparison: "gt", severity: "critical" },
      { value: 70, comparison: "gt", severity: "warning" },
    ]);
  });
});
