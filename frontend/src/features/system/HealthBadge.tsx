import { useQuery } from "@tanstack/react-query";

import { ApiError } from "../../api/client";
import { fetchReadiness } from "../../api/system";

type BackendState = "checking" | "ready" | "degraded" | "unreachable";

const PRESENTATION: Record<BackendState, { label: string; dot: string }> = {
  checking: { label: "Checking backend…", dot: "bg-offline" },
  ready: { label: "All systems ready", dot: "bg-healthy" },
  degraded: { label: "Database unavailable", dot: "bg-warning" },
  unreachable: { label: "Backend unreachable", dot: "bg-critical" },
};

export function HealthBadge() {
  const query = useQuery({
    queryKey: ["system", "readiness"],
    queryFn: ({ signal }) => fetchReadiness(signal),
    refetchInterval: 10_000,
    retry: false,
  });

  let state: BackendState;
  if (query.isPending) state = "checking";
  else if (query.isSuccess) state = "ready";
  // 503 from /ready = API is up but a dependency is down. Anything else = can't reach API.
  else if (query.error instanceof ApiError && query.error.status === 503) state = "degraded";
  else state = "unreachable";

  const { label, dot } = PRESENTATION[state];
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2 text-sm text-ink">
      <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dot}`} />
      {label}
    </div>
  );
}
