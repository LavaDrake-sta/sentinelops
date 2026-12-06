import { apiGet } from "./client";

export interface ReadinessResponse {
  status: "ready" | "not_ready";
  checks: Record<string, "ok" | "error">;
}

export function fetchReadiness(signal?: AbortSignal): Promise<ReadinessResponse> {
  return apiGet<ReadinessResponse>("/ready", { signal });
}
