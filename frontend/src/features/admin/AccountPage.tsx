import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, apiPost } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";

const field = "rounded-md border border-rule bg-surface px-3 py-2 text-base";

export function AccountPage() {
  const { user } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const change = useMutation({
    mutationFn: () => apiPost<null>("/v1/auth/password", { current_password: current, new_password: next }),
    onSuccess: () => {
      setCurrent("");
      setNext("");
    },
  });

  return (
    <div className="flex max-w-xl flex-col gap-8">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">{user.display_name}</h1>
        <p className="text-muted">
          {user.email}, {user.role}. {ROLE_TEXT[user.role]}
        </p>
      </div>
      <form
        className="flex flex-col gap-4 rounded-md border border-rule bg-surface p-5"
        onSubmit={(e) => {
          e.preventDefault();
          change.mutate();
        }}
      >
        <h2 className="text-lg font-bold">Change password</h2>
        <label className="flex flex-col gap-1 text-sm">
          Current password
          <input type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} className={field} />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          New password (12 or more characters)
          <input type="password" autoComplete="new-password" required minLength={12} value={next} onChange={(e) => setNext(e.target.value)} className={field} />
        </label>
        {change.isSuccess && <p role="status" className="text-sm">Password changed. Your other sessions were signed out.</p>}
        {change.error && (
          <p role="alert" className="text-sm text-critical">
            {change.error instanceof ApiError ? change.error.detail : "Could not reach the backend."}
          </p>
        )}
        <button type="submit" disabled={change.isPending} className="self-start rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85 disabled:opacity-60">
          {change.isPending ? "Saving…" : "Change password"}
        </button>
      </form>
    </div>
  );
}

export const ROLE_TEXT: Record<string, string> = {
  viewer: "Can see everything, change nothing.",
  operator: "Can also acknowledge and resolve alerts and review incidents.",
  admin: "Can also manage servers, agent tokens, alert rules and users.",
};
