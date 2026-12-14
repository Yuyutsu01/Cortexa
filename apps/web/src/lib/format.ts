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
