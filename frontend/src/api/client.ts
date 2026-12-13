/** Thin fetch wrapper. All API calls go through here so errors are handled uniformly. */

import type { ApiErrorBody } from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, message: string, body: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }

  /** The human-readable message from the API's error envelope, if there is one. */
  get detail(): string {
    const error = (this.body as ApiErrorBody | null)?.error;
    return error?.message ?? this.message;
  }
}

async function request<T>(method: string, path: string, body?: unknown, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    method,
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      // CSRF guard the API requires on changes (a cross-site form cannot set it).
      "X-Requested-With": "SentinelOps",
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const parsed: unknown = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(response.status, `${method} ${path} failed with ${response.status}`, parsed);
  }
  return parsed as T;
}

export function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  return request<T>("GET", path, undefined, init);
}

export function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("POST", path, body ?? {});
}

export function apiDelete(path: string): Promise<null> {
  return request<null>("DELETE", path);
}

export function apiPatch<T>(path: string, body: unknown): Promise<T> {
  return request<T>("PATCH", path, body);
}

export function apiPut<T>(path: string, body: unknown): Promise<T> {
  return request<T>("PUT", path, body);
}
