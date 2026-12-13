import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, apiPost } from "../api/client";
import type { User } from "../api/types";

export function LoginPage({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => apiPost<User>("/v1/auth/login", { email, password }),
    onSuccess: onSignedIn,
  });
  const error =
    login.error instanceof ApiError
      ? login.error.status === 429
        ? "Too many failed attempts. Wait a few minutes and try again."
        : login.error.detail
      : login.error
        ? "Could not reach the backend."
        : null;

  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="flex w-full max-w-sm flex-col gap-6">
        <div className="flex items-center gap-2.5">
          <svg aria-hidden="true" viewBox="0 0 24 24" className="h-7 w-7">
            <circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" strokeWidth="2" />
            <circle cx="12" cy="12" r="4" className="fill-healthy" />
          </svg>
          <span className="text-xl font-bold tracking-tight">SentinelOps</span>
        </div>
        <form
          className="flex flex-col gap-4 rounded-md border border-rule bg-surface p-6"
          onSubmit={(e) => {
            e.preventDefault();
            login.mutate();
          }}
        >
          <h1 className="text-lg font-bold">Sign in</h1>
          <label className="flex flex-col gap-1 text-sm">
            Email
            <input
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="rounded-md border border-rule bg-surface px-3 py-2 text-base"
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            Password
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="rounded-md border border-rule bg-surface px-3 py-2 text-base"
            />
          </label>
          {error && <p role="alert" className="text-sm text-critical">{error}</p>}
          <button type="submit" disabled={login.isPending} className="rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85 disabled:opacity-60">
            {login.isPending ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <p className="text-sm text-muted">Accounts are created by an admin. Ask yours for access.</p>
      </div>
    </main>
  );
}
