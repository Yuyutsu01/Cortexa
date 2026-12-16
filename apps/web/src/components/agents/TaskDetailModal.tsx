"use client";

import { useState } from "react";
import { RotateCcw, Square, Wrench } from "lucide-react";
import { agentApi, type TaskStatus } from "@/lib/api";
import { useAsync, useInterval } from "@/lib/hooks";
import { formatDateTime, humanize } from "@/lib/format";
import { ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { StatusChip } from "@/components/ui/StatusChip";
import { useToast } from "@/components/ui/Toaster";

const ACTIVE: TaskStatus[] = ["pending", "running", "waiting"];
const TONE_COLORS: Record<string, string> = {
  succeeded: "var(--good)",
  failed: "var(--critical)",
  running: "var(--series-1)",
  waiting: "var(--accent-1)",
  pending: "rgba(255,255,255,0.35)",
  cancelled: "rgba(255,255,255,0.35)",
};

export function TaskDetailModal({
  orgId,
  taskId,
  onClose,
  canAct,
  onChanged,
}: {
  orgId: string;
  taskId: string | null;
  onClose: () => void;
  canAct: boolean;
  onChanged?: () => void;
}) {
  const toast = useToast();
  const [stack, setStack] = useState<string[]>([]);
  const current = stack.length ? stack[stack.length - 1] : taskId;
  const task = useAsync(current ? () => agentApi.get(orgId, current) : null, [orgId, current]);
  const active = !!task.data && ACTIVE.includes(task.data.status);
  useInterval(() => void task.reload(), 2000, active);

  const close = () => {
    setStack([]);
    onClose();
  };

  const act = async (kind: "cancel" | "retry") => {
    if (!current) return;
    try {
      await (kind === "cancel" ? agentApi.cancel(orgId, current) : agentApi.retry(orgId, current));
      toast.success(kind === "cancel" ? "Task cancelled" : "Task re-queued");
      await task.reload();
      onChanged?.();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Action failed");
    }
  };

  const t = task.data;
  return (
    <Modal
      open={!!taskId}
      wide
      title={t ? humanize(t.agent_type) : "Task"}
      description={current ?? undefined}
      onClose={close}
    >
      <ErrorAlert error={task.error} />
      {!t ? (
        <div style={{ display: "grid", gap: 10 }}>
          <Skeleton height={28} />
          <Skeleton height={160} />
        </div>
      ) : (
        <div style={{ display: "grid", gap: 18 }}>
          <div className="toolbar">
            <div className="toolbar-group">
              <StatusChip status={t.status} />
              <span className="muted" style={{ fontSize: 12.5 }}>
                Attempt {t.attempts}/{t.max_attempts}
                {t.finished_at ? ` · finished ${formatDateTime(t.finished_at)}` : ""}
              </span>
            </div>
            <div className="toolbar-group">
              {stack.length > 0 && (
                <button
                  className="btn btn-sm btn-ghost"
                  onClick={() => setStack((s) => s.slice(0, -1))}
                >
                  ← Back to parent
                </button>
              )}
              {canAct && ACTIVE.includes(t.status) && (
                <button className="btn btn-sm btn-danger" onClick={() => act("cancel")}>
                  <Square size={12} /> Cancel
                </button>
              )}
              {canAct && (t.status === "failed" || t.status === "cancelled") && (
                <button className="btn btn-sm" onClick={() => act("retry")}>
                  <RotateCcw size={13} /> Retry
                </button>
              )}
            </div>
          </div>

          {t.error && <ErrorAlert error={t.error} />}

          {t.children.length > 0 && (
            <div>
              <div className="nav-label" style={{ padding: 0 }}>
                Child tasks
              </div>
              <div className="infra-list">
                {t.children.map((c) => (
                  <button
                    key={c.id}
                    className="infra-row"
                    style={{
                      cursor: "pointer",
                      textAlign: "left",
                      color: "inherit",
                      font: "inherit",
                    }}
                    onClick={() => setStack((s) => [...s, c.id])}
                  >
                    <div className="grow">
                      <div className="name">{humanize(c.agent_type)}</div>
                      <div className="sub">
                        {c.error ||
                          (c.finished_at
                            ? `Finished ${formatDateTime(c.finished_at)}`
                            : "In progress")}
                      </div>
                    </div>
                    <StatusChip status={c.status} />
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-2" style={{ gap: 16 }}>
            <div>
              <div className="nav-label" style={{ padding: 0 }}>
                History
              </div>
              <ul className="timeline">
                {t.events.map((e) => (
                  <li
                    key={e.id}
                    style={{
                      ["--chip" as string]: e.to_status
                        ? TONE_COLORS[e.to_status]
                        : "rgba(255,255,255,0.2)",
                    }}
                  >
                    <div>{e.message || (e.to_status ? humanize(e.to_status) : "")}</div>
                    <div className="when">
                      {formatDateTime(e.created_at)}
                      {e.kind === "transition" && e.to_status
                        ? ` · ${e.from_status} → ${e.to_status}`
                        : ""}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
            <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
              {t.tool_calls.length > 0 && (
                <div>
                  <div className="nav-label" style={{ padding: 0 }}>
                    Tool calls
                  </div>
                  <ul className="insight-list">
                    {t.tool_calls.map((c) => (
                      <li key={c.id}>
                        <Wrench size={13} />
                        <span>
                          <span className="tool-tag">{c.tool_name}</span>{" "}
                          <span className="muted">
                            {c.status === "success" ? `${c.duration_ms} ms` : `error: ${c.error}`}
                          </span>
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div>
                <div className="nav-label" style={{ padding: 0 }}>
                  Output
                </div>
                <pre className="code-block">
                  {t.output ? JSON.stringify(t.output, null, 2) : "// not finished yet"}
                </pre>
              </div>
            </div>
          </div>
        </div>
      )}
    </Modal>
  );
}
