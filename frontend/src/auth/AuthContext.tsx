import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, type ReactNode } from "react";

import { ApiError, apiGet } from "../api/client";
import type { User, UserRole } from "../api/types";
import { LoginPage } from "./LoginPage";

const RANK: Record<UserRole, number> = { viewer: 0, operator: 1, admin: 2 };

interface Auth {
  user: User;
  /** True when the signed-in user has at least this role. */
  can: (role: UserRole) => boolean;
}

const AuthContext = createContext<Auth | null>(null);

export const meKey = ["auth", "me"] as const;

export function authFor(user: User): Auth {
  return { user, can: (role) => RANK[user.role] >= RANK[role] };
}

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth outside <AuthGate>");
  return auth;
}

export function AuthProvider({ user, children }: { user: User; children: ReactNode }) {
  return <AuthContext.Provider value={authFor(user)}>{children}</AuthContext.Provider>;
}

/** Shows the sign-in page until there is a session, then the app. */
export function AuthGate({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const me = useQuery({
    queryKey: meKey,
    queryFn: () => apiGet<User>("/v1/auth/me"),
    retry: false,
    staleTime: 60_000,
  });

  if (me.isPending) return <p className="p-8 text-muted">Loading…</p>;
  if (me.isError) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return (
        <LoginPage
          onSignedIn={(user) => {
            // Nothing cached from before sign-in leaks into the session. The "me" query
            // itself stays: this gate is subscribed to it.
            queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
            queryClient.setQueryData(meKey, user);
          }}
        />
      );
    }
    return (
      <p role="alert" className="p-8 text-critical">
        Could not reach the backend. Check that it is running, then reload.
      </p>
    );
  }
  return <AuthProvider user={me.data}>{children}</AuthProvider>;
}

/** Renders children only for users with at least `role`; others get a plain explanation. */
export function RequireRole({ role, children }: { role: UserRole; children: ReactNode }) {
  const { can, user } = useAuth();
  if (can(role)) return <>{children}</>;
  return (
    <p role="alert" className="rounded-md border border-rule bg-surface p-4">
      This page needs the {role} role. You are signed in as {user.role}; an admin can change that.
    </p>
  );
}
