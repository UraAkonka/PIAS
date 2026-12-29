// API client: attaches Bearer token, Idempotency-Key and X-Correlation-ID,
// maps the unified error envelope {error:{code,message,details}} to ApiError.
import { AUTH_DISABLED, getAccessToken } from "./auth";

export class ApiError extends Error {
  status: number;
  code: string;
  details: any;
  constructor(status: number, code: string, message: string, details?: any) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function newIdempotencyKey(): string {
  return (crypto as any).randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function newCorrelationId(): string {
  return newIdempotencyKey();
}

export interface ApiOptions {
  method?: string;
  body?: any;
  headers?: Record<string, string>;
  idempotencyKey?: string;
}

export async function api<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Correlation-ID": newCorrelationId(),
    ...(options.headers || {}),
  };
  if (AUTH_DISABLED) {
    headers["X-Debug-User"] = localStorage.getItem("ias_demo_user") || "demo";
    headers["X-Debug-Roles"] = localStorage.getItem("ias_demo_role") || "client";
  } else {
    const token = getAccessToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;

  // API gateway origin (the SPA is served on a separate port, 8090, while the
  // gateway with /api/v1/* lives on port 80). Override with VITE_API_BASE.
  const apiBase = (import.meta as any).env?.VITE_API_BASE || "";
  const url = apiBase && path.startsWith("/") ? apiBase + path : path;

  const resp = await fetch(url, {
    method: options.method || "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (resp.status === 204) return undefined as T;
  const text = await resp.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { error: { code: "INVALID_RESPONSE", message: text } };
  }
  if (!resp.ok) {
    const err = data?.error || {};
    throw new ApiError(resp.status, err.code || "ERROR", err.message || resp.statusText, err.details);
  }
  return data as T;
}

/** GraphQL-запрос к AC-07 Аналитике (POST /api/v1/graphql). */
export async function graphql<T = any>(query: string, variables?: Record<string, any>): Promise<T> {
  const data = await api<any>("/api/v1/graphql", { method: "POST", body: { query, variables: variables || {} } });
  if (data?.errors?.length) {
    throw new ApiError(400, "GRAPHQL_ERROR", data.errors[0].message || "GraphQL error", data.errors);
  }
  return data.data as T;
}
