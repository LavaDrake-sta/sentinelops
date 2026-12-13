import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, apiGet, apiPatch, apiPost } from "../../api/client";
import type { User, UserRole } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { formatAgo } from "../../lib/format";
import { ROLE_TEXT } from "./AccountPage";

const usersKey = ["admin", "users"] as const;
const field = "rounded-md border border-rule bg-surface px-3 py-2 text-base";
const ROLES: UserRole[] = ["viewer", "operator", "admin"];

function errorText(error: unknown): string | null {
  if (!error) return null;
  return error instanceof ApiError ? error.detail : "Could not reach the backend.";
}

function NewUser({ onDone }: { onDone: () => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({ email: "", display_name: "", role: "viewer" as UserRole, password: "" });
  const create = useMutation({
    mutationFn: () => apiPost<User>("/v1/users", form),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: usersKey });
      onDone();
    },
  });
  return (
    <form
      className="grid gap-4 rounded-md border border-rule bg-paper/60 p-4 sm:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <label className="flex flex-col gap-1 text-sm">
        Name
        <input required value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} className={field} />
      </label>
      <label className="flex flex-col gap-1 text-sm">
        Email
        <input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} className={field} />
      </label>
      <label className="flex flex-col gap-1 text-sm">
        Role
        <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as UserRole })} className={field}>
          {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <span className="text-xs text-muted">{ROLE_TEXT[form.role]}</span>
      </label>
      <label className="flex flex-col gap-1 text-sm">
        First password (they can change it)
        <input type="password" autoComplete="new-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} className={field} />
      </label>
      {create.error && <p role="alert" className="text-critical sm:col-span-2">{errorText(create.error)}</p>}
      <div className="flex gap-2 sm:col-span-2">
        <button type="submit" disabled={create.isPending} className="rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85 disabled:opacity-60">
          {create.isPending ? "Adding…" : "Add user"}
        </button>
        <button type="button" onClick={onDone} className="rounded-md border border-rule bg-surface px-4 py-2 hover:border-ink">Cancel</button>
      </div>
    </form>
  );
}

export function UsersPage() {
  const { user: me } = useAuth();
  const queryClient = useQueryClient();
  const users = useQuery({ queryKey: usersKey, queryFn: () => apiGet<User[]>("/v1/users") });
  const [adding, setAdding] = useState(false);
  const update = useMutation({
    mutationFn: ({ id, changes }: { id: string; changes: Partial<User> }) => apiPatch<User>(`/v1/users/${id}`, changes),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: usersKey }),
  });
  const list = users.data ?? [];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <h1 className="text-3xl font-bold tracking-tight">Users</h1>
          <p className="text-lg text-muted">
            {list.filter((u) => u.is_active).length} active of {list.length}. Changing someone's role or turning them off signs
            them out at once.
          </p>
        </div>
        {!adding && (
          <button type="button" onClick={() => setAdding(true)} className="rounded-md bg-ink px-4 py-2 text-paper hover:bg-ink/85">
            Add user
          </button>
        )}
      </div>
      {adding && <NewUser onDone={() => setAdding(false)} />}
      {update.error && <p role="alert" className="text-critical">{errorText(update.error)}</p>}
      {users.isPending ? (
        <p className="text-muted">Loading users…</p>
      ) : (
        <div className="overflow-x-auto rounded-md border border-rule bg-surface">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-rule text-left text-muted">
                {["Name", "Email", "Role", "Last sign-in", "Access"].map((h) => (
                  <th key={h} scope="col" className="px-4 py-2 font-normal">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {list.map((u) => (
                <tr key={u.id} className={u.is_active ? "" : "text-muted"}>
                  <th scope="row" className="px-4 py-2 text-left font-bold">
                    {u.display_name}
                    {u.id === me.id && <span className="ml-2 text-xs font-normal text-muted">you</span>}
                  </th>
                  <td className="px-4 py-2">{u.email}</td>
                  <td className="px-4 py-2">
                    <label className="sr-only" htmlFor={`role-${u.id}`}>Role of {u.display_name}</label>
                    <select
                      id={`role-${u.id}`}
                      value={u.role}
                      onChange={(e) => update.mutate({ id: u.id, changes: { role: e.target.value as UserRole } })}
                      className="rounded border border-rule bg-surface px-2 py-1"
                    >
                      {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                    </select>
                  </td>
                  <td className="px-4 py-2">{u.last_login_at ? formatAgo(u.last_login_at) : "never"}</td>
                  <td className="px-4 py-2">
                    <button
                      type="button"
                      onClick={() => update.mutate({ id: u.id, changes: { is_active: !u.is_active } })}
                      className="underline-offset-2 hover:underline"
                    >
                      {u.is_active ? "Turn off" : "Turn on"}
                      <span className="sr-only"> {u.display_name}</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
