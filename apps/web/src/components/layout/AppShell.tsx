"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  Activity,
  BookOpen,
  Bot,
  Building2,
  Cable,
  Handshake,
  Inbox,
  LayoutDashboard,
  LogOut,
  Menu,
  Plug,
  ScrollText,
  Server,
  Target,
  TrendingUp,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import { useSession } from "@/lib/session";
import { useSystemHealth } from "@/lib/hooks";
import { ROLE_LABELS } from "@/lib/format";
import { Avatar } from "@/components/ui/primitives";

interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  desc: string;
}

const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Sales",
    items: [
      {
        href: "/dashboard",
        label: "Overview",
        icon: LayoutDashboard,
        desc: "Workspace pulse at a glance",
      },
      {
        href: "/leads",
        label: "Leads",
        icon: Target,
        desc: "Prospects, scores and agent insights",
      },
      { href: "/deals", label: "Deals", icon: Handshake, desc: "Pipeline by stage" },
      {
        href: "/revenue",
        label: "Revenue",
        icon: TrendingUp,
        desc: "Forecast, funnel and AI insights",
      },
    ],
  },
  {
    label: "AI swarm",
    items: [
      { href: "/agents", label: "Agents", icon: Bot, desc: "Agent catalog and live task log" },
      {
        href: "/outbox",
        label: "Outbox",
        icon: Inbox,
        desc: "Agent drafts awaiting your approval",
      },
      {
        href: "/knowledge",
        label: "Knowledge",
        icon: BookOpen,
        desc: "Documents agents retrieve from",
      },
    ],
  },
  {
    label: "Workspace",
    items: [
      {
        href: "/integrations",
        label: "Integrations",
        icon: Plug,
        desc: "Inbound webhooks, email, Slack and CRM",
      },
      { href: "/mcp", label: "MCP", icon: Cable, desc: "Connect Claude and other AI clients" },
      {
        href: "/organizations",
        label: "Workspaces",
        icon: Building2,
        desc: "Organizations you belong to",
      },
      { href: "/members", label: "Members", icon: Users, desc: "People and RBAC roles" },
      {
        href: "/audit",
        label: "Audit Log",
        icon: ScrollText,
        desc: "Immutable trail of every change",
      },
      { href: "/system", label: "System", icon: Server, desc: "Infrastructure health & probes" },
    ],
  },
];
const NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);

export function BrandMark() {
  return (
    <div className="brand">
      <div className="brand-mark">
        <div className="liquid-orb" />
        <span>C</span>
      </div>
      <div>
        <div className="brand-name">CORTEXA</div>
        <div className="brand-tag">AI Sales Automation</div>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { status, user, organizations, activeOrg, setActiveOrgId, logout } = useSession();
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const { score, pending: healthPending } = useSystemHealth(30000);

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
  }, [status, router]);

  useEffect(() => setOpen(false), [pathname]);

  if (status !== "authenticated" || !user) {
    return (
      <div className="boot" aria-busy="true" aria-label="Loading">
        <div className="boot-orb" />
      </div>
    );
  }

  const current = NAV.find((n) => pathname?.startsWith(n.href)) ?? NAV[0];

  const healthBadge = healthPending
    ? { cls: "badge", label: "Checking…", dot: "dot-warning" }
    : score === 100
      ? { cls: "badge badge-good", label: "All systems go", dot: "dot-good" }
      : score > 0
        ? { cls: "badge badge-warning", label: "Degraded", dot: "dot-warning" }
        : { cls: "badge badge-critical", label: "API offline", dot: "dot-critical" };

  return (
    <div className="shell">
      <aside className={`glass sidebar${open ? " open" : ""}`} aria-label="Primary">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <BrandMark />
          {open && (
            <button
              className="btn btn-ghost icon-btn btn-sm"
              onClick={() => setOpen(false)}
              aria-label="Close menu"
            >
              <X size={16} />
            </button>
          )}
        </div>

        <div className="org-switch">
          <div className="nav-label" style={{ padding: 0, margin: 0 }}>
            Workspace
          </div>
          {organizations.length > 0 ? (
            <select
              className="select"
              value={activeOrg?.id ?? ""}
              onChange={(e) => setActiveOrgId(e.target.value)}
              aria-label="Active workspace"
            >
              {organizations.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          ) : (
            <Link href="/organizations" className="btn btn-sm btn-block" style={{ marginTop: 8 }}>
              Create a workspace
            </Link>
          )}
          {activeOrg && (
            <div className="card-subtitle" style={{ marginTop: 8 }}>
              You are{" "}
              <b style={{ color: "var(--text-secondary)" }}>
                {ROLE_LABELS[activeOrg.current_user_role]}
              </b>
            </div>
          )}
        </div>

        <nav className="nav-scroll">
          {NAV_GROUPS.map((group) => (
            <div key={group.label} style={{ marginBottom: 14 }}>
              <div className="nav-label">{group.label}</div>
              <div className="nav">
                {group.items.map((item) => {
                  const active = item === current;
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      className={`nav-item${active ? " active" : ""}`}
                      aria-current={active ? "page" : undefined}
                    >
                      <item.icon size={18} />
                      {item.label}
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="profile">
            <div className="user-cell">
              <Avatar name={user.full_name} email={user.email} size="sm" />
              <div style={{ minWidth: 0 }}>
                <div className="name">{user.full_name || user.email.split("@")[0]}</div>
                <div className="sub">{user.email}</div>
              </div>
            </div>
            <button
              className="btn btn-ghost icon-btn btn-sm"
              onClick={async () => {
                await logout();
                router.replace("/login");
              }}
              aria-label="Sign out"
              title="Sign out"
            >
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="glass topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button
              className="btn icon-btn menu-toggle"
              onClick={() => setOpen(true)}
              aria-label="Open menu"
            >
              <Menu size={18} />
            </button>
            <div className="topbar-title">
              <h1>{current.label}</h1>
              <p>{current.desc}</p>
            </div>
          </div>
          <div className="topbar-actions">
            <Link href="/system" className={healthBadge.cls} title="System health">
              <span className={`dot ${healthBadge.dot}`} />
              {healthBadge.label}
            </Link>
            <span className="badge badge-accent">
              <Activity size={13} />
              Iteration 7
            </span>
          </div>
        </header>
        {children}
      </div>
    </div>
  );
}
