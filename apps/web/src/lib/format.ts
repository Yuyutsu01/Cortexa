import type { UserRole } from "./api";

const ACTION_LABELS: Record<string, string> = {
  "user.registered": "Account registered",
  "user.login": "Signed in",
  "user.logout": "Signed out",
  "user.updated": "Profile updated",
  "user.deactivated": "Account deactivated",
  "organization.created": "Workspace created",
  "organization.updated": "Workspace updated",
  "organization.archived": "Workspace archived",
  "membership.added": "Member added",
  "membership.role_changed": "Role changed",
  "membership.removed": "Member removed",
  "agent_task.created": "Agent task queued",
  "agent_task.cancelled": "Agent task cancelled",
  "agent_task.retried": "Agent task retried",
  "lead.created": "Lead created",
  "lead.updated": "Lead updated",
  "lead.deleted": "Lead deleted",
  "deal.created": "Deal created",
  "deal.updated": "Deal updated",
  "deal.deleted": "Deal deleted",
  "knowledge.added": "Knowledge added",
  "knowledge.deleted": "Knowledge removed",
  "integration.created": "Integration added",
  "integration.updated": "Integration updated",
  "integration.deleted": "Integration removed",
  "integration.secret_rotated": "Signing secret rotated",
  "message.approved": "Message approved",
  "message.discarded": "Draft discarded",
};

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action.replace(/[._]/g, " ");
}

export type ActionTone = "user" | "org" | "member" | "other";

export function actionTone(action: string): ActionTone {
  if (action.startsWith("user.")) return "user";
  if (action.startsWith("organization.")) return "org";
  if (action.startsWith("membership.")) return "member";
  return "other";
}

export const ROLE_LABELS: Record<UserRole, string> = {
  owner: "Owner",
  admin: "Admin",
  member: "Member",
  viewer: "Viewer",
};

/**
 * Parse an API timestamp. Naive values (no offset, as SQLite returns) are UTC
 * on the server, so treat them as UTC rather than browser-local time.
 */
export function parseApiDate(iso: string): Date {
  // Date-only values ("2026-01-30") are calendar dates: show them as local midnight.
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return new Date(`${iso}T00:00:00`);
  const hasZone = /([zZ]|[+-]\d{2}:?\d{2})$/.test(iso);
  return new Date(hasZone ? iso : `${iso}Z`);
}

export function timeAgo(iso: string, now: number = Date.now()): string {
  const diff = Math.max(0, now - parseApiDate(iso).getTime());
  const s = Math.floor(diff / 1000);
  if (s < 45) return "just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d}d ago`;
  return parseApiDate(iso).toLocaleDateString();
}

export function formatDateTime(iso: string): string {
  return parseApiDate(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function initials(name: string | null | undefined, email?: string): string {
  const source = (name && name.trim()) || email || "?";
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "?";
}

export function slugify(value: string): string {
  return value
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 100);
}

/** Deterministic hue from a string, for avatar gradients. */
export function hueFor(value: string): number {
  let h = 0;
  for (let i = 0; i < value.length; i++) h = (h * 31 + value.charCodeAt(i)) % 360;
  return h;
}

const ACRONYMS: Record<string, string> = {
  vp: "VP",
  crm: "CRM",
  smtp: "SMTP",
  ai: "AI",
  sso: "SSO",
};

export function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const words = value.replace(/:/g, " · ").replace(/[._]/g, " ").split(" ");
  const text = words.map((w) => ACRONYMS[w.toLowerCase()] ?? w).join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function money(value: number | string | null | undefined, currency = "USD"): string {
  const n = typeof value === "string" ? Number(value) : value;
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    maximumFractionDigits: Number.isInteger(n) || n >= 1000 ? 0 : 2,
  }).format(n);
}

export function compactMoney(value: number, currency = "USD"): string {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

export function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`;
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  return `${Math.round(seconds / 60)} min`;
}

export type Tone = "good" | "warning" | "critical" | "accent" | "neutral" | "info";

const STATUS_TONES: Record<string, Tone> = {
  // tasks
  pending: "neutral",
  running: "info",
  waiting: "accent",
  succeeded: "good",
  failed: "critical",
  cancelled: "neutral",
  // leads
  new: "neutral",
  enriched: "info",
  qualified: "good",
  unqualified: "warning",
  contacted: "accent",
  meeting_scheduled: "accent",
  converted: "good",
  lost: "critical",
  // deals
  prospecting: "neutral",
  qualification: "info",
  proposal: "accent",
  negotiation: "warning",
  won: "good",
  // messages / integrations
  draft: "warning",
  approved: "info",
  sent: "good",
  discarded: "neutral",
  active: "good",
  disabled: "neutral",
};

export function toneFor(status: string): Tone {
  return STATUS_TONES[status] ?? "neutral";
}
