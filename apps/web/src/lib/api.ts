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

/* ------------------------------------------------------------------ */
/* Iteration 4: agent runtime                                           */
/* ------------------------------------------------------------------ */

export type TaskStatus = "pending" | "running" | "waiting" | "succeeded" | "failed" | "cancelled";
export const TASK_STATUSES: TaskStatus[] = [
  "pending",
  "running",
  "waiting",
  "succeeded",
  "failed",
  "cancelled",
];

export interface AgentDescriptor {
  name: string;
  title: string;
  description: string;
  input_schema: {
    properties?: Record<string, { type?: string; description?: string }>;
    required?: string[];
  };
  tools: string[];
  subject_type: string | null;
}

export interface ToolDescriptor {
  name: string;
  description: string;
  mutates: boolean;
}

export interface AgentTask {
  id: string;
  agent_type: string;
  status: TaskStatus;
  priority: number;
  input: Record<string, unknown>;
  output: Record<string, unknown> | null;
  error: string | null;
  attempts: number;
  max_attempts: number;
  started_at: string | null;
  finished_at: string | null;
  parent_id: string | null;
  subject_type: string | null;
  subject_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskEvent {
  id: string;
  kind: "transition" | "log";
  from_status: string | null;
  to_status: string | null;
  message: string;
  data: Record<string, unknown> | null;
  created_at: string;
}

export interface ToolCall {
  id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  status: string;
  error: string | null;
  duration_ms: number;
  created_at: string;
}

export interface TaskDetail extends AgentTask {
  events: TaskEvent[];
  children: AgentTask[];
  tool_calls: ToolCall[];
}

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const entries = Object.entries(params).filter(
    ([, v]) => v !== undefined && v !== null && v !== ""
  );
  return entries.length
    ? "?" +
        entries
          .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
          .join("&")
    : "";
}

export const agentApi = {
  agents: (orgId: string) =>
    request<DataEnvelope<AgentDescriptor[]>>(`/organizations/${orgId}/agents`).then((r) => r.data),
  tools: (orgId: string) =>
    request<DataEnvelope<ToolDescriptor[]>>(`/organizations/${orgId}/tools`).then((r) => r.data),
  list: (
    orgId: string,
    params: {
      page?: number;
      pageSize?: number;
      status?: TaskStatus | "";
      rootOnly?: boolean;
      subjectId?: string;
    } = {}
  ) =>
    request<Paginated<AgentTask>>(
      `/organizations/${orgId}/tasks${qs({
        page: params.page ?? 1,
        page_size: params.pageSize ?? 20,
        status: params.status,
        root_only: params.rootOnly,
        subject_id: params.subjectId,
      })}`
    ),
  stats: (orgId: string) =>
    request<DataEnvelope<{ by_status: Record<TaskStatus, number>; total: number }>>(
      `/organizations/${orgId}/tasks/stats`
    ).then((r) => r.data),
  get: (orgId: string, taskId: string) =>
    request<DataEnvelope<TaskDetail>>(`/organizations/${orgId}/tasks/${taskId}`).then(
      (r) => r.data
    ),
  create: (orgId: string, agentType: string, input: Record<string, unknown>) =>
    request<DataEnvelope<AgentTask>>(`/organizations/${orgId}/tasks`, {
      method: "POST",
      body: JSON.stringify({ agent_type: agentType, input }),
    }).then((r) => r.data),
  cancel: (orgId: string, taskId: string) =>
    request<DataEnvelope<AgentTask>>(`/organizations/${orgId}/tasks/${taskId}/cancel`, {
      method: "POST",
    }).then((r) => r.data),
  retry: (orgId: string, taskId: string) =>
    request<DataEnvelope<AgentTask>>(`/organizations/${orgId}/tasks/${taskId}/retry`, {
      method: "POST",
    }).then((r) => r.data),
};

/* ------------------------------------------------------------------ */
/* Iteration 5: CRM                                                     */
/* ------------------------------------------------------------------ */

export type LeadStatus =
  | "new"
  | "enriched"
  | "qualified"
  | "unqualified"
  | "contacted"
  | "meeting_scheduled"
  | "converted"
  | "lost";
export const LEAD_STATUSES: LeadStatus[] = [
  "new",
  "enriched",
  "qualified",
  "unqualified",
  "contacted",
  "meeting_scheduled",
  "converted",
  "lost",
];

export type Channel = "email" | "call" | "meeting" | "chat" | "slack" | "sms" | "webhook" | "note";
export type Direction = "inbound" | "outbound" | "internal";

export interface Lead {
  id: string;
  full_name: string;
  email: string | null;
  company: string | null;
  title: string | null;
  phone: string | null;
  website: string | null;
  source: string | null;
  status: LeadStatus;
  score: number | null;
  score_reason: string | null;
  attributes: Record<string, any>;
  last_contacted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Interaction {
  id: string;
  lead_id: string;
  channel: Channel;
  direction: Direction;
  subject: string | null;
  body: string;
  occurred_at: string;
}

export interface LeadInput {
  full_name: string;
  email?: string | null;
  company?: string | null;
  title?: string | null;
  website?: string | null;
  source?: string | null;
  notes?: string | null;
  run_pipeline?: boolean;
}

export interface LeadContext {
  text: string;
  token_estimate: number;
  interactions_included: number;
  interactions_total: number;
  truncated: boolean;
  sources: { chunk_id: string; document_title: string; score: number; content: string }[];
}

export const leadApi = {
  list: (
    orgId: string,
    params: {
      page?: number;
      pageSize?: number;
      status?: LeadStatus | "";
      q?: string;
      sortBy?: string;
    } = {}
  ) =>
    request<Paginated<Lead>>(
      `/organizations/${orgId}/leads${qs({
        page: params.page ?? 1,
        page_size: params.pageSize ?? 20,
        status: params.status,
        q: params.q,
        sort_by: params.sortBy,
      })}`
    ),
  get: (orgId: string, leadId: string) =>
    request<DataEnvelope<Lead>>(`/organizations/${orgId}/leads/${leadId}`).then((r) => r.data),
  create: (orgId: string, input: LeadInput) =>
    request<DataEnvelope<Lead>>(`/organizations/${orgId}/leads`, {
      method: "POST",
      body: JSON.stringify(input),
    }).then((r) => r.data),
  update: (orgId: string, leadId: string, patch: Partial<LeadInput> & { status?: LeadStatus }) =>
    request<DataEnvelope<Lead>>(`/organizations/${orgId}/leads/${leadId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }).then((r) => r.data),
  remove: (orgId: string, leadId: string) =>
    request<void>(`/organizations/${orgId}/leads/${leadId}`, { method: "DELETE" }),
  interactions: (orgId: string, leadId: string) =>
    request<DataEnvelope<Interaction[]>>(
      `/organizations/${orgId}/leads/${leadId}/interactions`
    ).then((r) => r.data),
  addInteraction: (
    orgId: string,
    leadId: string,
    input: {
      channel: Channel;
      direction: Direction;
      subject?: string;
      body: string;
      analyze?: boolean;
    }
  ) =>
    request<DataEnvelope<Interaction>>(`/organizations/${orgId}/leads/${leadId}/interactions`, {
      method: "POST",
      body: JSON.stringify(input),
    }).then((r) => r.data),
  runPipeline: (orgId: string, leadId: string, autoFollowUp = true) =>
    request<DataEnvelope<AgentTask>>(`/organizations/${orgId}/leads/${leadId}/pipeline`, {
      method: "POST",
      body: JSON.stringify({ auto_follow_up: autoFollowUp }),
    }).then((r) => r.data),
  context: (orgId: string, leadId: string, query?: string) =>
    request<DataEnvelope<LeadContext>>(
      `/organizations/${orgId}/leads/${leadId}/context${qs({ query })}`
    ).then((r) => r.data),
};

export type DealStage =
  "prospecting" | "qualification" | "proposal" | "negotiation" | "won" | "lost";
export const DEAL_STAGES: DealStage[] = [
  "prospecting",
  "qualification",
  "proposal",
  "negotiation",
  "won",
  "lost",
];

export interface Deal {
  id: string;
  name: string;
  lead_id: string | null;
  amount: string;
  currency: string;
  stage: DealStage;
  probability: number;
  expected_close_date: string | null;
  closed_at: string | null;
  created_at: string;
  updated_at: string;
}

export const dealApi = {
  list: (orgId: string) =>
    request<Paginated<Deal>>(`/organizations/${orgId}/deals?page_size=100`).then((r) => r.data),
  create: (
    orgId: string,
    input: {
      name: string;
      amount: string;
      stage: DealStage;
      lead_id?: string | null;
      expected_close_date?: string | null;
    }
  ) =>
    request<DataEnvelope<Deal>>(`/organizations/${orgId}/deals`, {
      method: "POST",
      body: JSON.stringify(input),
    }).then((r) => r.data),
  update: (
    orgId: string,
    dealId: string,
    patch: Partial<Pick<Deal, "stage" | "amount" | "name">>
  ) =>
    request<DataEnvelope<Deal>>(`/organizations/${orgId}/deals/${dealId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }).then((r) => r.data),
  remove: (orgId: string, dealId: string) =>
    request<void>(`/organizations/${orgId}/deals/${dealId}`, { method: "DELETE" }),
};

/* ------------------------------------------------------------------ */
/* Iteration 6: knowledge & RAG                                         */
/* ------------------------------------------------------------------ */

export interface KnowledgeDocument {
  id: string;
  title: string;
  source: string;
  chunk_count: number;
  created_at: string;
}

export interface SearchResult {
  chunk_id: string;
  document_id: string;
  document_title: string;
  position: number;
  content: string;
  score: number;
}

export interface AskResponse {
  answer: string;
  answerable: boolean;
  engine: string;
  citations: SearchResult[];
}

export const knowledgeApi = {
  list: (orgId: string) =>
    request<Paginated<KnowledgeDocument>>(
      `/organizations/${orgId}/knowledge/documents?page_size=100`
    ),
  add: (orgId: string, title: string, content: string) =>
    request<DataEnvelope<KnowledgeDocument>>(`/organizations/${orgId}/knowledge/documents`, {
      method: "POST",
      body: JSON.stringify({ title, content }),
    }).then((r) => r.data),
  remove: (orgId: string, documentId: string) =>
    request<void>(`/organizations/${orgId}/knowledge/documents/${documentId}`, {
      method: "DELETE",
    }),
  ask: (orgId: string, question: string) =>
    request<DataEnvelope<AskResponse>>(`/organizations/${orgId}/knowledge/ask`, {
      method: "POST",
      body: JSON.stringify({ question }),
    }).then((r) => r.data),
  stats: (orgId: string) =>
    request<DataEnvelope<{ documents: number; chunks: number; embedder: string }>>(
      `/organizations/${orgId}/knowledge/stats`
    ).then((r) => r.data),
};

/* ------------------------------------------------------------------ */
/* Iteration 7: integrations, outbox & revenue                          */
/* ------------------------------------------------------------------ */

export type IntegrationType =
  "inbound_webhook" | "slack" | "email_smtp" | "outbound_webhook" | "crm_webhook" | "sandbox";

export interface Integration {
  id: string;
  name: string;
  type: IntegrationType;
  status: "active" | "disabled";
  config: Record<string, unknown>;
  event_count: number;
  last_event_at: string | null;
  last_error: string | null;
  inbound_url: string | null;
  created_at: string;
  signing_secret?: string;
}

export type MessageStatus = "draft" | "approved" | "sent" | "failed" | "discarded";

export interface OutboundMessage {
  id: string;
  lead_id: string | null;
  channel: Channel;
  to_address: string | null;
  subject: string | null;
  body: string;
  status: MessageStatus;
  purpose: string | null;
  created_by_task_id: string | null;
  approved_at: string | null;
  sent_at: string | null;
  error: string | null;
  delivery: Record<string, unknown>;
  created_at: string;
}

export interface RevenueSummary {
  generated_at: string;
  currency: string;
  pipeline: { stage: DealStage; count: number; amount: number; weighted_amount: number }[];
  open_pipeline_amount: number;
  weighted_forecast: number;
  won_amount_90d: number;
  lost_amount_90d: number;
  won_count_90d: number;
  lost_count_90d: number;
  win_rate: number | null;
  avg_won_deal_size: number | null;
  avg_sales_cycle_days: number | null;
  closing_next_30d: { count: number; amount: number };
  stale_deals: {
    id: string;
    name: string;
    stage: DealStage;
    amount: number;
    days_in_stage: number;
  }[];
  lead_funnel: { status: LeadStatus; count: number }[];
  total_leads: number;
  sales_ready_rate: number | null;
  conversion_rate: number | null;
  channel_activity_30d: {
    channel: Channel;
    inbound: number;
    outbound: number;
    internal: number;
    total: number;
  }[];
  agent_performance: {
    agent_type: string;
    total: number;
    succeeded: number;
    failed: number;
    active: number;
    success_rate: number | null;
    avg_duration_seconds: number | null;
  }[];
  outbox: {
    awaiting_approval: number;
    approved_pending_delivery: number;
    sent_30d: number;
    failed: number;
  };
}

export interface RevenueInsights {
  headline: string;
  highlights: string[];
  risks: string[];
  recommendations: string[];
}

export const integrationApi = {
  list: (orgId: string) =>
    request<DataEnvelope<Integration[]>>(`/organizations/${orgId}/integrations`).then(
      (r) => r.data
    ),
  create: (
    orgId: string,
    input: { name: string; type: IntegrationType; config: Record<string, unknown> }
  ) =>
    request<DataEnvelope<Integration>>(`/organizations/${orgId}/integrations`, {
      method: "POST",
      body: JSON.stringify(input),
    }).then((r) => r.data),
  update: (orgId: string, id: string, patch: { status?: "active" | "disabled"; name?: string }) =>
    request<DataEnvelope<Integration>>(`/organizations/${orgId}/integrations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }).then((r) => r.data),
  rotate: (orgId: string, id: string) =>
    request<DataEnvelope<Integration>>(`/organizations/${orgId}/integrations/${id}/rotate-secret`, {
      method: "POST",
    }).then((r) => r.data),
  remove: (orgId: string, id: string) =>
    request<void>(`/organizations/${orgId}/integrations/${id}`, { method: "DELETE" }),
};

// ---------------------------------------------------------------------------
// MCP access (Iteration 8)
// ---------------------------------------------------------------------------

export type McpScope = "read" | "write";

export interface McpKey {
  id: string;
  name: string;
  scope: McpScope;
  key_prefix: string;
  created_at: string;
  last_used_at: string | null;
  call_count: number;
  revoked_at: string | null;
  is_active: boolean;
}

export interface McpKeyWithSecret extends McpKey {
  key: string;
}

export interface McpToolInfo {
  name: string;
  description: string;
  scope: McpScope;
}

export interface McpServerInfo {
  endpoint: string;
  tools: McpToolInfo[];
  agents: string[];
}

export const mcpApi = {
  keys: (orgId: string) =>
    request<DataEnvelope<McpKey[]>>(`/organizations/${orgId}/mcp/keys`).then((r) => r.data),
  create: (orgId: string, input: { name: string; scope: McpScope }) =>
    request<DataEnvelope<McpKeyWithSecret>>(`/organizations/${orgId}/mcp/keys`, {
      method: "POST",
      body: JSON.stringify(input),
    }).then((r) => r.data),
  revoke: (orgId: string, keyId: string) =>
    request<DataEnvelope<McpKey>>(`/organizations/${orgId}/mcp/keys/${keyId}/revoke`, {
      method: "POST",
    }).then((r) => r.data),
  info: (orgId: string) =>
    request<DataEnvelope<McpServerInfo>>(`/organizations/${orgId}/mcp/info`).then((r) => r.data),
};

export const outboxApi = {
  list: (orgId: string, status?: MessageStatus | "", leadId?: string) =>
    request<Paginated<OutboundMessage>>(
      `/organizations/${orgId}/outbox${qs({ page_size: 100, status, lead_id: leadId })}`
    ),
  edit: (orgId: string, id: string, patch: { subject?: string; body?: string }) =>
    request<DataEnvelope<OutboundMessage>>(`/organizations/${orgId}/outbox/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }).then((r) => r.data),
  approve: (orgId: string, id: string) =>
    request<DataEnvelope<OutboundMessage>>(`/organizations/${orgId}/outbox/${id}/approve`, {
      method: "POST",
    }).then((r) => r.data),
  discard: (orgId: string, id: string) =>
    request<DataEnvelope<OutboundMessage>>(`/organizations/${orgId}/outbox/${id}/discard`, {
      method: "POST",
    }).then((r) => r.data),
};

export const revenueApi = {
  summary: (orgId: string) =>
    request<DataEnvelope<RevenueSummary>>(`/organizations/${orgId}/revenue/summary`).then(
      (r) => r.data
    ),
  insights: (orgId: string) =>
    request<DataEnvelope<AgentTask>>(`/organizations/${orgId}/revenue/insights`, {
      method: "POST",
    }).then((r) => r.data),
};
