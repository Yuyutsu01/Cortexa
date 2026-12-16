"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Bot, ChevronLeft, ChevronRight, Play, Wrench } from "lucide-react";
import { TASK_STATUSES, agentApi, leadApi, type AgentDescriptor, type TaskStatus } from "@/lib/api";
import { useAsync, useInterval } from "@/lib/hooks";
import { canWrite, useSession } from "@/lib/session";
import { duration, humanize, parseApiDate, timeAgo } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { StatusChip } from "@/components/ui/StatusChip";
import { TaskDetailModal } from "@/components/agents/TaskDetailModal";
import { useToast } from "@/components/ui/Toaster";

const SYSTEM_AGENTS = new Set(["message_delivery", "crm_sync"]);

export default function AgentsPage() {
  const { activeOrg } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const writable = canWrite(activeOrg?.current_user_role);

  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<TaskStatus | "">("");
  const [rootOnly, setRootOnly] = useState(true);
  useEffect(() => setPage(1), [orgId, status, rootOnly]);

  const agents = useAsync(orgId ? () => agentApi.agents(orgId) : null, [orgId]);
  const stats = useAsync(orgId ? () => agentApi.stats(orgId) : null, [orgId]);
  const tasks = useAsync(
    orgId ? () => agentApi.list(orgId, { page, pageSize: 15, status, rootOnly }) : null,
    [orgId, page, status, rootOnly]
  );
  const active =
    !!stats.data &&
    stats.data.by_status.pending + stats.data.by_status.running + stats.data.by_status.waiting > 0;
  useInterval(
    () => {
      void stats.reload();
      void tasks.reload();
    },
    2500,
    active
  );

  const [openTask, setOpenTask] = useState<string | null>(null);
  const [runAgent, setRunAgent] = useState<AgentDescriptor | null>(null);
  const [leadId, setLeadId] = useState("");
  const leads = useAsync(
    orgId && runAgent?.subject_type === "lead"
      ? () => leadApi.list(orgId, { pageSize: 100 })
      : null,
    [orgId, runAgent?.name]
  );
  const [busy, setBusy] = useState(false);

  if (!orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState icon={Bot} title="No workspace selected" />
        </section>
      </div>
    );
  }

  const refresh = () => {
    void stats.reload();
    void tasks.reload();
  };

  const onRun = async (e: FormEvent) => {
    e.preventDefault();
    if (!runAgent) return;
    setBusy(true);
    try {
      const input = runAgent.subject_type === "lead" ? { lead_id: leadId } : {};
      const task = await agentApi.create(orgId, runAgent.name, input);
      toast.success(`${runAgent.title} queued`);
      setRunAgent(null);
      setLeadId("");
      refresh();
      setOpenTask(task.id);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not start agent");
    } finally {
      setBusy(false);
    }
  };

  const meta = tasks.data?.pagination;
  const runnable = (a: AgentDescriptor) =>
    !SYSTEM_AGENTS.has(a.name) && (a.subject_type === "lead" || a.name === "revenue_insights");

  return (
    <div className="page">
      <div
        className="grid grid-4 stagger"
        style={{ gridTemplateColumns: "repeat(6, minmax(0, 1fr))" }}
      >
        {TASK_STATUSES.map((s) => (
          <button
            key={s}
            className={`glass glass-interactive stat`}
            style={{ cursor: "pointer", border: "none", color: "inherit", textAlign: "left" }}
            onClick={() => setStatus((cur) => (cur === s ? "" : s))}
            aria-pressed={status === s}
          >
            <StatusChip status={s} />
            <div className="stat-value">{stats.data ? stats.data.by_status[s] : "—"}</div>
            <div className="stat-foot">{status === s ? "Filtering — click to clear" : "tasks"}</div>
          </button>
        ))}
      </div>

      <section className="glass card">
        <div className="card-head">
          <div>
            <div className="card-title">Agent swarm</div>
            <div className="card-subtitle">
              Each agent can only use the tools listed on it; every call is recorded
            </div>
          </div>
        </div>
        <ErrorAlert error={agents.error} />
        {!agents.data ? (
          <Skeleton height={180} />
        ) : (
          <div className="grid grid-3">
            {agents.data.map((a) => (
              <div key={a.name} className="deal-card agent-card">
                <div className="toolbar">
                  <b>{a.title}</b>
                  {SYSTEM_AGENTS.has(a.name) && <span className="chip chip-neutral">System</span>}
                </div>
                <p className="card-subtitle" style={{ minHeight: 54 }}>
                  {a.description}
                </p>
                <div className="tools">
                  {a.tools.length ? (
                    a.tools.map((t) => (
                      <span key={t} className="tool-tag">
                        <Wrench size={10} /> {t}
                      </span>
                    ))
                  ) : (
                    <span className="card-subtitle">Uses channel integrations directly</span>
                  )}
                </div>
                {writable && runnable(a) && (
                  <button
                    className="btn btn-sm"
                    style={{ width: "fit-content" }}
                    onClick={() => setRunAgent(a)}
                  >
                    <Play size={12} /> Run
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="glass card">
        <div className="card-head">
          <div>
            <div className="card-title">Task log</div>
            <div className="card-subtitle">
              {active ? "Live — agents are working" : "Every unit of agent work, with full history"}
            </div>
          </div>
          <div className="toolbar-group">
            <label className="checkbox">
              <input
                type="checkbox"
                checked={rootOnly}
                onChange={(e) => setRootOnly(e.target.checked)}
              />
              Hide child tasks
            </label>
            <select
              className="select select-sm"
              style={{ width: 150 }}
              value={status}
              onChange={(e) => setStatus(e.target.value as TaskStatus | "")}
              aria-label="Filter by status"
            >
              <option value="">All statuses</option>
              {TASK_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </select>
          </div>
        </div>
        <ErrorAlert error={tasks.error} />
        {tasks.data && tasks.data.data.length === 0 ? (
          <EmptyState icon={Bot} title="No tasks yet">
            Run the pipeline on a lead, or receive an inbound message, to put the swarm to work.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>Status</th>
                  <th>Attempts</th>
                  <th>Duration</th>
                  <th>Queued</th>
                </tr>
              </thead>
              <tbody>
                {tasks.data?.data.map((t) => (
                  <tr key={t.id} className="link-row" onClick={() => setOpenTask(t.id)}>
                    <td>
                      <div className="name" style={{ fontWeight: 650 }}>
                        {humanize(t.agent_type)}
                      </div>
                      {t.error && (
                        <div className="sub" style={{ color: "var(--critical-text)" }}>
                          {t.error.slice(0, 80)}
                        </div>
                      )}
                    </td>
                    <td>
                      <StatusChip status={t.status} />
                    </td>
                    <td className="mono">
                      {t.attempts}/{t.max_attempts}
                    </td>
                    <td className="mono">
                      {t.started_at && t.finished_at
                        ? duration(
                            (parseApiDate(t.finished_at).getTime() -
                              parseApiDate(t.started_at).getTime()) /
                              1000
                          )
                        : "—"}
                    </td>
                    <td className="muted">{timeAgo(t.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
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

      <Modal
        open={!!runAgent}
        title={`Run ${runAgent?.title ?? ""}`}
        description={runAgent?.description}
        onClose={() => setRunAgent(null)}
      >
        <form className="auth-form" onSubmit={onRun}>
          {runAgent?.subject_type === "lead" && (
            <div className="field">
              <label htmlFor="run-lead">Lead</label>
              <select
                id="run-lead"
                className="select"
                required
                value={leadId}
                onChange={(e) => setLeadId(e.target.value)}
              >
                <option value="">Select a lead…</option>
                {leads.data?.data.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.full_name}
                    {l.company ? ` · ${l.company}` : ""}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setRunAgent(null)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              <Play size={14} /> Run agent
            </button>
          </div>
        </form>
      </Modal>

      <TaskDetailModal
        orgId={orgId}
        taskId={openTask}
        onClose={() => setOpenTask(null)}
        canAct={writable}
        onChanged={refresh}
      />
    </div>
  );
}
