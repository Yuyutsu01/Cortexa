/**
 * Cortexa API Client.
 *
 * Typed wrappers around the FastAPI backend: health probes, authentication,
 * organizations, memberships, and the audit trail. Errors from the backend's
 * `{ error: { code, message, details } }` envelope are surfaced as `ApiError`.
 */

export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(
  /\/$/,
  ""
);
const API_V1 = `${API_BASE_URL}/api/v1`;
const TOKEN_KEY = "cortexa.token";

/* ------------------------------------------------------------------ */
/* Types mirroring backend schemas                                     */
/* ------------------------------------------------------------------ */

export type UserRole = "owner" | "admin" | "member" | "viewer";
export type OrgStatus = "active" | "suspended" | "archived";

export const USER_ROLES: UserRole[] = ["owner", "admin", "member", "viewer"];

export interface HealthResponse {
  status: "ok" | "degraded" | "unhealthy";
  version: string;
  environment: string;
  timestamp: string;
  latencyMs?: number;
}

export interface ComponentHealth {
  status: "healthy" | "unhealthy";
  message: string;
}

export interface ReadinessResponse {
  status: "ready" | "not_ready";
  timestamp: string;
  components: {
    database: ComponentHealth;
    redis: ComponentHealth;
  };
  latencyMs?: number;
}

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_superuser: boolean;
  created_at: string;
  updated_at: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  status: OrgStatus;
  created_at: string;
  updated_at: string;
}

export interface OrganizationWithRole extends Organization {
  current_user_role: UserRole;
}

export interface Member {
  id: string;
  organization_id: string;
  user_id: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  user: User | null;
}

export interface AuditLog {
  id: string;
  organization_id: string | null;
  user_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  changes: Record<string, unknown> | null;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
}

export interface PaginationMeta {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
}

export interface Paginated<T> {
  data: T[];
  pagination: PaginationMeta;
}

interface DataEnvelope<T> {
  data: T;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

/* ------------------------------------------------------------------ */
/* Token storage                                                       */
/* ------------------------------------------------------------------ */

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) window.localStorage.setItem(TOKEN_KEY, token);
  else window.localStorage.removeItem(TOKEN_KEY);
}

/* ------------------------------------------------------------------ */
/* Core request helper                                                 */
/* ------------------------------------------------------------------ */

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

type UnauthorizedHandler = () => void;
let onUnauthorized: UnauthorizedHandler | null = null;

/** Register a callback fired when an authenticated request returns 401. */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  onUnauthorized = handler;
}

interface ValidationDetail {
  loc?: (string | number)[];
  msg?: string;
}

function describeValidation(details: unknown): string | null {
  if (!Array.isArray(details) || details.length === 0) return null;
  const first = details[0] as ValidationDetail;
  const field = first.loc?.filter((p) => p !== "body").join(".");
  if (!first.msg) return null;
  return field ? `${field}: ${first.msg}` : first.msg;
}

async function request<T>(path: string, init: RequestInit = {}, auth = true): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const token = getToken();
  if (auth && token) headers.set("Authorization", `Bearer ${token}`);

  let res: Response;
  try {
    res = await fetch(`${API_V1}${path}`, { ...init, headers, cache: "no-store" });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "Cannot reach the Cortexa API. Is the backend running?");
  }

  if (res.status === 204) return undefined as T;

  const body: unknown = await res.json().catch(() => null);

  if (!res.ok) {
    const err = (body as { error?: { code?: string; message?: string; details?: unknown } } | null)
      ?.error;
    const message =
      (err?.code === "VALIDATION_ERROR" && describeValidation(err.details)) ||
      err?.message ||
      `Request failed with HTTP ${res.status}`;
    if (res.status === 401 && auth && onUnauthorized) onUnauthorized();
    throw new ApiError(res.status, err?.code ?? `HTTP_${res.status}`, message, err?.details);
  }

  return body as T;
}

/* ------------------------------------------------------------------ */
/* Health probes (root-level, never throw)                              */
/* ------------------------------------------------------------------ */

export async function fetchHealth(): Promise<HealthResponse> {
  const start = performance.now();
  try {
    const res = await fetch(`${API_BASE_URL}/health`, { cache: "no-store" });
    const latencyMs = Math.round(performance.now() - start);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = (await res.json()) as HealthResponse;
    return { ...data, latencyMs };
  } catch {
    return {
      status: "unhealthy",
      version: "unknown",
      environment: "unknown",
      timestamp: new Date().toISOString(),
      latencyMs: Math.round(performance.now() - start),
    };
  }
}

export async function fetchReadiness(): Promise<ReadinessResponse> {
  const start = performance.now();
  try {
    const res = await fetch(`${API_BASE_URL}/health/ready`, { cache: "no-store" });
    const latencyMs = Math.round(performance.now() - start);
    // 503 still carries a valid readiness body describing the failing components.
    const data = (await res.json()) as ReadinessResponse;
    return { ...data, latencyMs };
  } catch (error) {
    const message = error instanceof Error ? error.message : "Failed to reach API endpoint";
    return {
      status: "not_ready",
      timestamp: new Date().toISOString(),
      latencyMs: Math.round(performance.now() - start),
      components: {
        database: { status: "unhealthy", message },
        redis: { status: "unhealthy", message },
      },
    };
  }
}

/* ------------------------------------------------------------------ */
/* Auth                                                                */
/* ------------------------------------------------------------------ */

export const authApi = {
  login: (email: string, password: string) =>
    request<TokenResponse>(
      "/auth/login",
      { method: "POST", body: JSON.stringify({ email, password }) },
      false
    ),
  register: (email: string, password: string, fullName?: string) =>
    request<DataEnvelope<User>>(
      "/auth/register",
      {
        method: "POST",
        body: JSON.stringify({ email, password, full_name: fullName || null }),
      },
      false
    ).then((r) => r.data),
  me: () => request<DataEnvelope<User>>("/auth/me").then((r) => r.data),
  logout: () => request<{ message: string }>("/auth/logout", { method: "POST" }),
};

/* ------------------------------------------------------------------ */
/* Organizations                                                       */
/* ------------------------------------------------------------------ */

export const orgApi = {
  list: () => request<DataEnvelope<OrganizationWithRole[]>>("/organizations").then((r) => r.data),
  create: (name: string, slug: string) =>
    request<DataEnvelope<Organization>>("/organizations", {
      method: "POST",
      body: JSON.stringify({ name, slug }),
    }).then((r) => r.data),
  update: (orgId: string, patch: { name?: string; status?: OrgStatus }) =>
    request<DataEnvelope<Organization>>(`/organizations/${orgId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }).then((r) => r.data),
};

/* ------------------------------------------------------------------ */
/* Members                                                             */
/* ------------------------------------------------------------------ */

function pageQuery(page: number, pageSize: number, order: "asc" | "desc" = "desc"): string {
  return `?page=${page}&page_size=${pageSize}&sort_by=created_at&order=${order}`;
}

export const memberApi = {
  list: (orgId: string, page = 1, pageSize = 20) =>
    request<Paginated<Member>>(`/organizations/${orgId}/members${pageQuery(page, pageSize)}`),
  add: (orgId: string, email: string, role: UserRole) =>
    request<DataEnvelope<Member>>(`/organizations/${orgId}/members`, {
      method: "POST",
      body: JSON.stringify({ email, role }),
    }).then((r) => r.data),
  updateRole: (orgId: string, userId: string, role: UserRole) =>
    request<DataEnvelope<Member>>(`/organizations/${orgId}/members/${userId}/role`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }).then((r) => r.data),
  remove: (orgId: string, userId: string) =>
    request<void>(`/organizations/${orgId}/members/${userId}`, { method: "DELETE" }),
};

/* ------------------------------------------------------------------ */
/* Audit trail                                                         */
/* ------------------------------------------------------------------ */

export const auditApi = {
  list: (orgId: string, page = 1, pageSize = 20, order: "asc" | "desc" = "desc") =>
    request<Paginated<AuditLog>>(
      `/organizations/${orgId}/audit-logs${pageQuery(page, pageSize, order)}`
    ),
};
