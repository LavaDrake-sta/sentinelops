import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";

import { meKey } from "../auth/AuthContext";
import { ApiError } from "./client";

// "Sign in required" from any data request means the session ended (expired, signed out
// elsewhere, access removed): re-check who we are, which brings back the sign-in page.
// The "who am I" query itself is skipped, or its own 401 would refetch it forever, and a
// wrong password (a plain 401 from /auth/login) is not a lost session.
function sessionEnded(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 401) return false;
  const code = (error.body as { error?: { code?: string } } | null)?.error?.code;
  return code === "sign_in_required";
}

export function createQueryClient(): QueryClient {
  const queryClient: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => {
        if (query.queryKey[0] !== "auth" && sessionEnded(error)) {
          void queryClient.invalidateQueries({ queryKey: meKey });
        }
      },
    }),
    mutationCache: new MutationCache({
      onError: (error) => {
        if (sessionEnded(error)) void queryClient.invalidateQueries({ queryKey: meKey });
      },
    }),
    defaultOptions: {
      queries: {
        staleTime: 5_000,
        refetchOnWindowFocus: false,
        // Retrying a 4xx cannot help (signed out, forbidden, not found); a 5xx might.
        retry: (failures, error) => !(error instanceof ApiError && error.status < 500) && failures < 3,
      },
    },
  });
  return queryClient;
}
