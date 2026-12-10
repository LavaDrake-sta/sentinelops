import { alertRule } from "../../test/fixtures";
import { describeCondition, describeScope, formatDuration } from "./describe";

describe("describeCondition", () => {
  it("reads like the alert titles", () => {
    expect(describeCondition(alertRule())).toBe("CPU > 90% for 5 min");
    expect(describeCondition(alertRule({ metric: "disk_percent", threshold: 85, duration_seconds: 0, resource_filter: "/var*" }))).toBe(
      "Disk (/var*) > 85%",
    );
    expect(describeCondition(alertRule({ metric: "heartbeat", comparison: null, threshold: null }))).toBe("Agent stops reporting");
    expect(describeCondition(alertRule({ metric: "service_down", duration_seconds: 30 }))).toBe("Watched service down for 30 s");
    expect(describeCondition(alertRule({ metric: "error_log_rate", threshold: 20 }))).toBe("More than 20 errors in 5 min");
  });

  it("describes anomaly rules in plain words", () => {
    expect(describeCondition(alertRule({ detection: "anomaly", sensitivity: 4, duration_seconds: 600 }))).toBe(
      "CPU unusually above this server's normal (sensitivity 4) over 10 min",
    );
  });

  it("formats durations and scopes", () => {
    expect(formatDuration(7200)).toBe("2 h");
    expect(describeScope(alertRule(), [], [])).toBe("All servers");
    expect(describeScope(alertRule({ group_id: "g1" }), [], [{ id: "g1", name: "shop" } as never])).toBe("Group shop");
  });
});
