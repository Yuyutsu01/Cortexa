"use client";

import Link from "next/link";
import { useMemo } from "react";
import {
  Bot,
  DollarSign,
  Inbox,
  Target,
  ArrowRight,
  Building2,
  Database,
  KeyRound,
  Layers,
  Lock,
  LogIn,
  LogOut,
  RefreshCw,
  ScrollText,
  Server,
  ShieldCheck,
  UserPlus,
  Users,
  type LucideIcon,
} from "lucide-react";
import { auditApi, memberApi, revenueApi, USER_ROLES, type UserRole } from "@/lib/api";
import { useAsync, useSystemHealth } from "@/lib/hooks";
import { canManage, useSession } from "@/lib/session";
import { actionLabel, actionTone, compactMoney, pct, ROLE_LABELS, timeAgo } from "@/lib/format";
import { LiquidGauge } from "@/components/effects/LiquidGauge";
import { ActivityChart, bucketByDay } from "@/components/charts/ActivityChart";
import { RoleDistribution } from "@/components/charts/RoleDistribution";
import { EmptyState, ErrorAlert, Skeleton, StatTile } from "@/components/ui/primitives";

const ACTION_ICONS: Record<string, LucideIcon> = {
  "user.registered": UserPlus,
  "user.login": LogIn,
  "user.logout": LogOut,
  "organization.created": Building2,
  "organization.updated": Building2,
  "membership.added": UserPlus,
  "membership.role_changed": KeyRound,
  "membership.removed": Users,
};

function greeting(): string {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 18) return "Good afternoon";
  return "Good evening";
}

export default function DashboardPage() {
  const { user, organizations, activeOrg } = useSession();
  const system = useSystemHealth(15000);
  const orgId = activeOrg?.id ?? null;
  const isManager = canManage(activeOrg?.current_user_role);

  const members = useAsync(orgId ? () => memberApi.list(orgId, 1, 100) : null, [orgId]);
  const revenue = useAsync(orgId ? () => revenueApi.summary(orgId) : null, [orgId]);
  const audit = useAsync(orgId && isManager ? () => auditApi.list(orgId, 1, 100) : null, [
    orgId,
    isManager,
  ]);

  const roleCounts = useMemo(() => {
    const counts = Object.fromEntries(USER_ROLES.map((r) => [r, 0])) as Record<UserRole, number>;
    members.data?.data.forEach((m) => {
      if (m.is_active) counts[m.role] += 1;
    });
    return counts;
  }, [members.data]);

  const activity = useMemo(
    () => bucketByDay(audit.data?.data.map((l) => l.created_at) ?? [], 14),
    [audit.data]
  );
  const weekTotal = activity.slice(-7).reduce((s, p) => s + p.count, 0);
  const prevWeekTotal = activity.slice(0, 7).reduce((s, p) => s + p.count, 0);

  const userNames = useMemo(() => {
    const map = new Map<string, string>();
    members.data?.data.forEach((m) => {
      if (m.user) map.set(m.user_id, m.user.full_name || m.user.email);
    });
    return map;
  }, [members.data]);

  const firstName = user?.full_name?.split(" ")[0] || user?.email.split("@")[0] || "there";

  const infra = [
    {
      name: "FastAPI backend",
      sub:
        system.health?.version && system.health.version !== "unknown"
          ? `v${system.health.version} · ${system.health.latencyMs ?? "–"}ms`
          : "Liveness probe",
      ok: system.health?.status === "ok",
      checking: !system.health,
      icon: Server,
    },
    {
      name: "PostgreSQL",
      sub: "Async connection pool",
      ok: system.readiness?.components?.database?.status === "healthy",
      checking: !system.readiness,
      icon: Database,
    },
    {
      name: "Redis",
      sub: "Cache & event broker",
      ok: system.readiness?.components?.redis?.status === "healthy",
      checking: !system.readiness,
      icon: Layers,
    },
  ];

  return (
    <div className="page">
      {/* Hero */}
      <div className="grid grid-hero">
        <section className="glass hero">
          <div>
            <div className="hero-eyebrow">
              <span
                className={`dot ${system.pending ? "dot-warning" : system.score === 100 ? "dot-good" : system.score > 0 ? "dot-warning" : "dot-critical"}`}
              />
              {activeOrg ? activeOrg.name : "No workspace selected"}
            </div>
            <h2>
              {greeting()}, <span className="gradient-text">{firstName}</span>
            </h2>
            <p>
              {activeOrg
                ? `Here's the live pulse of your workspace — members, activity and infrastructure, refreshed in real time.`
                : "Create your first workspace to invite your team and start tracking activity."}
            </p>
            <div className="hero-actions">
              {activeOrg ? (
                <>
                  <Link href="/members" className="btn btn-primary">
                    <UserPlus size={16} /> Invite teammate
                  </Link>
                  <Link href="/audit" className="btn">
                    <ScrollText size={16} /> View audit log
                  </Link>
                </>
              ) : (
                <Link href="/organizations" className="btn btn-primary">
                  <Building2 size={16} /> Create workspace
                </Link>
              )}
            </div>
          </div>
          <div className="hero-orb-wrap">
            <LiquidGauge
              value={system.score}
              loading={system.pending}
              caption="System health"
              size={176}
            />
          </div>
        </section>

        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Infrastructure</div>
              <div className="card-subtitle">
                {system.lastChecked
                  ? `Checked ${system.lastChecked.toLocaleTimeString()}`
                  : "Probing services…"}
              </div>
            </div>
            <button
              className="btn btn-sm icon-btn"
              onClick={system.refresh}
              aria-label="Refresh health"
              disabled={system.loading}
            >
              <RefreshCw size={14} className={system.loading ? "spin" : ""} />
            </button>
          </div>
          <div className="infra-list">
            {infra.map((s) => (
              <div className="infra-row" key={s.name}>
                <span className="service-icon" style={{ width: 36, height: 36, borderRadius: 11 }}>
                  <s.icon size={16} />
                </span>
                <div className="grow">
                  <div className="name">{s.name}</div>
                  <div className="sub">{s.sub}</div>
                </div>
                <span
                  className={`badge ${s.checking ? "" : s.ok ? "badge-good" : "badge-critical"}`}
                >
                  <span
                    className={`dot ${s.checking ? "dot-warning" : s.ok ? "dot-good" : "dot-critical"}`}
                  />
                  {s.checking ? "Checking" : s.ok ? "Online" : "Down"}
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* KPIs */}
      <div className="grid grid-4 stagger">
        <StatTile
          icon={Building2}
          label="Workspaces"
          value={organizations.length}
          foot="Organizations you belong to"
          gradient="linear-gradient(135deg,#7c5cff,#4f46e5)"
          glow="rgba(124,92,255,0.8)"
        />
        <StatTile
          icon={Users}
          label="Active members"
          value={activeOrg ? (members.data?.pagination.total_items ?? 0) : "—"}
          foot={activeOrg ? `In ${activeOrg.name}` : "Select a workspace"}
          gradient="linear-gradient(135deg,#22d3ee,#0284c7)"
          glow="rgba(34,211,238,0.7)"
          loading={!!orgId && members.loading && !members.data}
        />
        <StatTile
          icon={ScrollText}
          label="Audit events"
          value={isManager ? (audit.data?.pagination.total_items ?? 0) : <Lock size={22} />}
          foot={
            isManager
              ? `${weekTotal} in the last 7 days${prevWeekTotal ? ` · ${weekTotal >= prevWeekTotal ? "▲" : "▼"} vs ${prevWeekTotal} prior` : ""}`
              : "Requires Admin or Owner"
          }
          gradient="linear-gradient(135deg,#f472b6,#be185d)"
          glow="rgba(244,114,182,0.7)"
          loading={isManager && audit.loading && !audit.data}
        />
        <StatTile
          icon={ShieldCheck}
          label="Your role"
          value={activeOrg ? ROLE_LABELS[activeOrg.current_user_role] : "—"}
          foot={isManager ? "Can manage members & settings" : "Read access to workspace"}
          gradient="linear-gradient(135deg,#fbbf24,#ea580c)"
          glow="rgba(251,191,36,0.7)"
        />
      </div>

      {/* Revenue & AI swarm */}
      {activeOrg && (
        <div className="grid grid-4 stagger">
          {(() => {
            const r = revenue.data;
            const cur = r?.currency ?? "USD";
            const runs = r?.agent_performance.reduce((n, a) => n + a.total, 0) ?? 0;
            const ok = r?.agent_performance.reduce((n, a) => n + a.succeeded, 0) ?? 0;
            const failed = r?.agent_performance.reduce((n, a) => n + a.failed, 0) ?? 0;
            return [
              <Link key="p" href="/revenue">
                <StatTile
                  icon={DollarSign}
                  label="Open pipeline"
                  value={r ? compactMoney(r.open_pipeline_amount, cur) : "—"}
                  foot={r ? `Forecast ${compactMoney(r.weighted_forecast, cur)}` : ""}
                  gradient="linear-gradient(135deg,#34d399,#059669)"
                  glow="rgba(52,211,153,0.7)"
                  loading={revenue.loading && !r}
                />
              </Link>,
              <Link key="l" href="/leads">
                <StatTile
                  icon={Target}
                  label="Leads"
                  value={r?.total_leads ?? "—"}
                  foot={r ? `${pct(r.sales_ready_rate)} sales-ready` : ""}
                  gradient="linear-gradient(135deg,#38bdf8,#6366f1)"
                  glow="rgba(56,189,248,0.7)"
                  loading={revenue.loading && !r}
                />
              </Link>,
              <Link key="o" href="/outbox">
                <StatTile
                  icon={Inbox}
                  label="Awaiting approval"
                  value={r?.outbox.awaiting_approval ?? "—"}
                  foot={r ? `${r.outbox.sent_30d} sent in 30 days` : ""}
                  gradient="linear-gradient(135deg,#f472b6,#a855f7)"
                  glow="rgba(244,114,182,0.7)"
                  loading={revenue.loading && !r}
                />
              </Link>,
              <Link key="a" href="/agents">
                <StatTile
                  icon={Bot}
                  label="Agent runs"
                  value={r ? runs : "—"}
                  foot={r ? `${ok} succeeded · ${failed} failed` : ""}
                  gradient="linear-gradient(135deg,#a78bfa,#4f46e5)"
                  glow="rgba(167,139,250,0.7)"
                  loading={revenue.loading && !r}
                />
              </Link>,
            ];
          })()}
        </div>
      )}

      {/* Activity + roles */}
      <div className="grid grid-split">
        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Workspace activity</div>
              <div className="card-subtitle">
                Audit events per day · last 14 days (latest 100 events)
              </div>
            </div>
            {isManager && audit.data && (
              <span className="badge badge-accent">{weekTotal} this week</span>
            )}
          </div>
          {!activeOrg ? (
            <EmptyState icon={ScrollText} title="No workspace yet">
              Create a workspace to start recording activity.
            </EmptyState>
          ) : !isManager ? (
            <EmptyState icon={Lock} title="Restricted to admins">
              Activity analytics are drawn from the audit trail, which only Admins and Owners can
              read.
            </EmptyState>
          ) : audit.error ? (
            <ErrorAlert error={audit.error} />
          ) : audit.loading && !audit.data ? (
            <Skeleton height={220} />
          ) : (
            <ActivityChart points={activity} label="events" />
          )}
        </section>

        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Team composition</div>
              <div className="card-subtitle">Active members by RBAC role</div>
            </div>
            <Link href="/members" className="btn btn-sm btn-ghost">
              Manage <ArrowRight size={14} />
            </Link>
          </div>
          {!activeOrg ? (
            <EmptyState icon={Users} title="No members yet" />
          ) : members.error ? (
            <ErrorAlert error={members.error} />
          ) : members.loading && !members.data ? (
            <Skeleton height={140} />
          ) : (
            <RoleDistribution counts={roleCounts} />
          )}
        </section>
      </div>

      {/* Recent activity feed */}
      {activeOrg && isManager && (
        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Recent activity</div>
              <div className="card-subtitle">Latest events from the immutable audit trail</div>
            </div>
            <Link href="/audit" className="btn btn-sm btn-ghost">
              Full log <ArrowRight size={14} />
            </Link>
          </div>
          {audit.loading && !audit.data ? (
            <div style={{ display: "grid", gap: 12 }}>
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} height={38} />
              ))}
            </div>
          ) : audit.data && audit.data.data.length > 0 ? (
            <ul className="feed">
              {audit.data.data.slice(0, 6).map((log) => {
                const Icon = ACTION_ICONS[log.action] ?? ScrollText;
                const actor = log.user_id
                  ? (userNames.get(log.user_id) ?? "Former member")
                  : "System";
                return (
                  <li key={log.id}>
                    <span className="feed-icon" data-tone={actionTone(log.action)}>
                      <Icon size={15} />
                    </span>
                    <div className="feed-body">
                      <div className="feed-title">{actionLabel(log.action)}</div>
                      <div className="feed-meta">
                        {actor} · {log.resource_type}
                        {log.ip_address ? ` · ${log.ip_address}` : ""}
                      </div>
                    </div>
                    <span className="feed-time">{timeAgo(log.created_at)}</span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <EmptyState icon={ScrollText} title="No events yet">
              Actions like adding members or changing roles will appear here.
            </EmptyState>
          )}
        </section>
      )}
    </div>
  );
}
