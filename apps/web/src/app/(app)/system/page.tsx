"use client";

import {
  Clock,
  Cpu,
  Database,
  ExternalLink,
  Layers,
  RefreshCw,
  Server,
  type LucideIcon,
} from "lucide-react";
import { API_BASE_URL } from "@/lib/api";
import { useSystemHealth } from "@/lib/hooks";
import { LiquidGauge } from "@/components/effects/LiquidGauge";

interface ServiceCardProps {
  icon: LucideIcon;
  title: string;
  probe: string;
  ok: boolean;
  checking: boolean;
  message: string;
  rows: [string, string][];
  tint: string;
}

function ServiceCard({
  icon: Icon,
  title,
  probe,
  ok,
  checking,
  message,
  rows,
  tint,
}: ServiceCardProps) {
  return (
    <section className="glass glass-interactive service">
      <div className="service-head">
        <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
          <span className="service-icon" style={{ color: tint }}>
            <Icon size={20} />
          </span>
          <div>
            <div className="card-title">{title}</div>
            <div className="card-subtitle">{probe}</div>
          </div>
        </div>
        <span className={`badge ${checking ? "" : ok ? "badge-good" : "badge-critical"}`}>
          <span className={`dot ${checking ? "dot-warning" : ok ? "dot-good" : "dot-critical"}`} />
          {checking ? "Checking" : ok ? "Healthy" : "Unhealthy"}
        </span>
      </div>
      <p className="card-subtitle" style={{ minHeight: 38 }}>
        {message}
      </p>
      <div>
        {rows.map(([k, v]) => (
          <div className="kv" key={k}>
            <span>{k}</span>
            <span>{v}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

export default function SystemPage() {
  const { health, readiness, loading, lastChecked, refresh, score, pending } =
    useSystemHealth(10000);
  const apiOk = health?.status === "ok";
  const db = readiness?.components?.database;
  const redis = readiness?.components?.redis;

  return (
    <div className="page">
      <section className="glass hero">
        <div>
          <div className="hero-eyebrow">
            <Cpu size={14} /> Infrastructure probes
          </div>
          <h2>
            {pending ? (
              "Probing services…"
            ) : readiness?.status === "ready" ? (
              <>
                All core systems <span className="gradient-text">operational</span>
              </>
            ) : (
              "System dependencies degraded"
            )}
          </h2>
          <p>
            Live liveness and readiness checks across FastAPI, PostgreSQL and Redis —
            auto-refreshing every 10 seconds.
          </p>
          <div className="hero-actions">
            <button className="btn" onClick={refresh} disabled={loading}>
              <RefreshCw size={16} className={loading ? "spin" : ""} />
              {loading ? "Checking…" : "Refresh now"}
            </button>
            <a
              href={`${API_BASE_URL}/docs`}
              target="_blank"
              rel="noopener noreferrer"
              className="btn btn-primary"
            >
              API docs <ExternalLink size={15} />
            </a>
          </div>
          {lastChecked && (
            <div
              className="card-subtitle"
              style={{ marginTop: 14, display: "flex", alignItems: "center", gap: 6 }}
            >
              <Clock size={13} /> Last checked {lastChecked.toLocaleTimeString()}
            </div>
          )}
        </div>
        <LiquidGauge value={score} loading={pending} caption="Stack health" size={190} />
      </section>

      <div className="grid grid-3 stagger">
        <ServiceCard
          icon={Server}
          title="FastAPI backend"
          probe="GET /health"
          ok={apiOk}
          checking={!health}
          message={
            apiOk
              ? "API process is alive and serving requests."
              : "The API did not respond to the liveness probe."
          }
          tint="#a78bfa"
          rows={[
            [
              "Version",
              health?.version && health.version !== "unknown" ? `v${health.version}` : "—",
            ],
            ["Environment", health?.environment ?? "—"],
            ["Round-trip", health?.latencyMs !== undefined ? `${health.latencyMs} ms` : "—"],
          ]}
        />
        <ServiceCard
          icon={Database}
          title="PostgreSQL"
          probe="GET /health/ready · database"
          ok={db?.status === "healthy"}
          checking={!readiness}
          message={db?.message ?? "Waiting for readiness probe…"}
          tint="#67e8f9"
          rows={[
            ["Driver", "asyncpg + SQLAlchemy 2.0"],
            ["Migrations", "Alembic"],
          ]}
        />
        <ServiceCard
          icon={Layers}
          title="Redis"
          probe="GET /health/ready · redis"
          ok={redis?.status === "healthy"}
          checking={!readiness}
          message={redis?.message ?? "Waiting for readiness probe…"}
          tint="#f9a8d4"
          rows={[
            ["Client", "redis.asyncio"],
            ["Round-trip", readiness?.latencyMs !== undefined ? `${readiness.latencyMs} ms` : "—"],
          ]}
        />
      </div>

      <div className="grid grid-2">
        <section className="glass card">
          <div className="card-head">
            <div className="card-title">Liveness payload</div>
            <span className="mono">GET /health</span>
          </div>
          <pre className="code-block">
            {health ? JSON.stringify(health, null, 2) : "// Loading…"}
          </pre>
        </section>
        <section className="glass card">
          <div className="card-head">
            <div className="card-title">Readiness payload</div>
            <span className="mono">GET /health/ready</span>
          </div>
          <pre className="code-block">
            {readiness ? JSON.stringify(readiness, null, 2) : "// Loading…"}
          </pre>
        </section>
      </div>
    </div>
  );
}
