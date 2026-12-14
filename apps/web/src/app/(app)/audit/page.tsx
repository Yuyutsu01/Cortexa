"use client";

import Link from "next/link";
import { Fragment, useEffect, useMemo, useState } from "react";
import {
  ArrowDownWideNarrow,
  ArrowUpNarrowWide,
  ChevronLeft,
  ChevronRight,
  Lock,
  RefreshCw,
  ScrollText,
} from "lucide-react";
import { auditApi, memberApi } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { canManage, useSession } from "@/lib/session";
import { actionLabel, actionTone, formatDateTime } from "@/lib/format";
import { EmptyState, ErrorAlert, Skeleton } from "@/components/ui/primitives";

const PAGE_SIZE = 20;

const TONE_BADGE: Record<string, string> = {
  user: "badge",
  org: "badge badge-accent",
  member: "badge",
  other: "badge",
};

export default function AuditPage() {
  const { activeOrg } = useSession();
  const orgId = activeOrg?.id ?? null;
  const isManager = canManage(activeOrg?.current_user_role);

  const [page, setPage] = useState(1);
  const [order, setOrder] = useState<"asc" | "desc">("desc");
  const [expanded, setExpanded] = useState<string | null>(null);

  useEffect(() => setPage(1), [orgId, order]);

  const logs = useAsync(
    orgId && isManager ? () => auditApi.list(orgId, page, PAGE_SIZE, order) : null,
    [orgId, isManager, page, order]
  );
  const members = useAsync(orgId ? () => memberApi.list(orgId, 1, 100) : null, [orgId]);

  const names = useMemo(() => {
    const map = new Map<string, string>();
    members.data?.data.forEach(
      (m) => m.user && map.set(m.user_id, m.user.full_name || m.user.email)
    );
    return map;
  }, [members.data]);

  if (!activeOrg) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState
            icon={ScrollText}
            title="No workspace selected"
            action={
              <Link href="/organizations" className="btn btn-primary">
                Go to workspaces
              </Link>
            }
          />
        </section>
      </div>
    );
  }

  if (!isManager) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState icon={Lock} title="Admins and Owners only">
            The audit trail contains sensitive security information. Ask a workspace Owner for
            elevated access.
          </EmptyState>
        </section>
      </div>
    );
  }

  const meta = logs.data?.pagination;

  return (
    <div className="page">
      <section className="glass card">
        <div className="card-head">
          <div>
            <div className="card-title">Audit trail · {activeOrg.name}</div>
            <div className="card-subtitle">
              {meta ? `${meta.total_items} immutable events` : "Loading…"} · click a row for details
            </div>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="btn btn-sm"
              onClick={() => setOrder((o) => (o === "desc" ? "asc" : "desc"))}
            >
              {order === "desc" ? (
                <ArrowDownWideNarrow size={14} />
              ) : (
                <ArrowUpNarrowWide size={14} />
              )}
              {order === "desc" ? "Newest first" : "Oldest first"}
            </button>
            <button
              className="btn btn-sm icon-btn"
              onClick={logs.reload}
              aria-label="Refresh"
              disabled={logs.loading}
            >
              <RefreshCw size={14} className={logs.loading ? "spin" : ""} />
            </button>
          </div>
        </div>

        <ErrorAlert error={logs.error} />

        {logs.loading && !logs.data ? (
          <div style={{ display: "grid", gap: 10 }}>
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} height={38} />
            ))}
          </div>
        ) : logs.data && logs.data.data.length === 0 ? (
          <EmptyState icon={ScrollText} title="No events recorded yet" />
        ) : (
          logs.data && (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Event</th>
                    <th>Actor</th>
                    <th>Resource</th>
                    <th>IP address</th>
                    <th>When</th>
                  </tr>
                </thead>
                <tbody>
                  {logs.data.data.map((log) => {
                    const open = expanded === log.id;
                    return (
                      <Fragment key={log.id}>
                        <tr
                          onClick={() => setExpanded(open ? null : log.id)}
                          style={{ cursor: "pointer" }}
                          aria-expanded={open}
                        >
                          <td>
                            <span className={TONE_BADGE[actionTone(log.action)]}>
                              {actionLabel(log.action)}
                            </span>
                          </td>
                          <td>
                            {log.user_id ? (
                              (names.get(log.user_id) ?? (
                                <span className="mono">{log.user_id.slice(0, 8)}</span>
                              ))
                            ) : (
                              <span className="muted">System</span>
                            )}
                          </td>
                          <td>
                            <span>{log.resource_type}</span>
                            {log.resource_id && (
                              <span className="mono"> · {log.resource_id.slice(0, 8)}</span>
                            )}
                          </td>
                          <td className="mono">{log.ip_address ?? "—"}</td>
                          <td className="muted" style={{ whiteSpace: "nowrap" }}>
                            {formatDateTime(log.created_at)}
                          </td>
                        </tr>
                        {open && (
                          <tr>
                            <td colSpan={5} style={{ background: "rgba(0,0,0,0.18)" }}>
                              <pre className="code-block">
                                {JSON.stringify(
                                  {
                                    action: log.action,
                                    resource: `${log.resource_type}:${log.resource_id ?? "-"}`,
                                    changes: log.changes,
                                    user_agent: log.user_agent,
                                    created_at: log.created_at,
                                  },
                                  null,
                                  2
                                )}
                              </pre>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        )}

        {meta && meta.total_pages > 1 && (
          <div className="pager">
            <span>
              Page {meta.page} of {meta.total_pages}
            </span>
            <div className="pager-buttons">
              <button
                className="btn btn-sm"
                disabled={!meta.has_prev}
                onClick={() => setPage((p) => p - 1)}
              >
                <ChevronLeft size={14} /> Prev
              </button>
              <button
                className="btn btn-sm"
                disabled={!meta.has_next}
                onClick={() => setPage((p) => p + 1)}
              >
                Next <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
