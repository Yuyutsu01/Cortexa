"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import {
  ArrowLeft,
  Bot,
  Check,
  Eye,
  MessageSquarePlus,
  Send,
  Sparkles,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import {
  LEAD_STATUSES,
  agentApi,
  leadApi,
  outboxApi,
  type Channel,
  type Direction,
  type LeadContext,
  type LeadStatus,
} from "@/lib/api";
import { useAsync, useInterval } from "@/lib/hooks";
import { canWrite, useSession } from "@/lib/session";
import { formatDateTime, humanize, timeAgo } from "@/lib/format";
import { LiquidGauge } from "@/components/effects/LiquidGauge";
import { BarList } from "@/components/charts/BarList";
import { EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { StatusChip } from "@/components/ui/StatusChip";
import { TaskDetailModal } from "@/components/agents/TaskDetailModal";
import { useToast } from "@/components/ui/Toaster";

const CHANNELS: Channel[] = ["email", "call", "meeting", "chat", "note"];

export default function LeadDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { activeOrg } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const writable = canWrite(activeOrg?.current_user_role);

  const lead = useAsync(orgId ? () => leadApi.get(orgId, id) : null, [orgId, id]);
  const timeline = useAsync(orgId ? () => leadApi.interactions(orgId, id) : null, [orgId, id]);
  const tasks = useAsync(
    orgId ? () => agentApi.list(orgId, { subjectId: id, rootOnly: true, pageSize: 10 }) : null,
    [orgId, id]
  );
  const drafts = useAsync(orgId ? () => outboxApi.list(orgId, "", id) : null, [orgId, id]);

  const anyActive = !!tasks.data?.data.some((t) =>
    ["pending", "running", "waiting"].includes(t.status)
  );
  const refreshAll = async () => {
    await Promise.all([lead.reload(), timeline.reload(), tasks.reload(), drafts.reload()]);
  };
  useInterval(() => void refreshAll(), 2500, anyActive);

  const [openTask, setOpenTask] = useState<string | null>(null);
  const [logOpen, setLogOpen] = useState(false);
  const [log, setLog] = useState({
    channel: "email" as Channel,
    direction: "inbound" as Direction,
    subject: "",
    body: "",
  });
  const [analyze, setAnalyze] = useState(true);
  const [busy, setBusy] = useState(false);
  const [context, setContext] = useState<LeadContext | null>(null);

  if (!orgId) return null;
  const l = lead.data;

  const runPipeline = async () => {
    setBusy(true);
    try {
      const task = await leadApi.runPipeline(orgId, id);
      toast.success("AI pipeline started");
      await tasks.reload();
      setOpenTask(task.id);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not start pipeline");
    } finally {
      setBusy(false);
    }
  };

  const changeStatus = async (status: LeadStatus) => {
    try {
      await leadApi.update(orgId, id, { status });
      await lead.reload();
      toast.success(`Status set to ${humanize(status)}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not update status");
    }
  };

  const onLog = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await leadApi.addInteraction(orgId, id, {
        ...log,
        subject: log.subject || undefined,
        analyze: analyze && log.direction === "inbound",
      });
      toast.success(
        analyze && log.direction === "inbound" ? "Logged — analysing message" : "Interaction logged"
      );
      setLogOpen(false);
      setLog({ channel: "email", direction: "inbound", subject: "", body: "" });
      await refreshAll();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not log interaction");
    } finally {
      setBusy(false);
    }
  };

  const messageAction = async (messageId: string, kind: "approve" | "discard") => {
    try {
      await (kind === "approve"
        ? outboxApi.approve(orgId, messageId)
        : outboxApi.discard(orgId, messageId));
      toast.success(kind === "approve" ? "Approved — sending" : "Draft discarded");
      await refreshAll();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Action failed");
    }
  };

  if (lead.error) {
    return (
      <div className="page">
        <ErrorAlert error={lead.error} />
        <Link href="/leads" className="btn btn-sm" style={{ width: "fit-content" }}>
          <ArrowLeft size={14} /> Back to leads
        </Link>
      </div>
    );
  }
  if (!l) {
    return (
      <div className="page">
        <Skeleton height={200} />
        <Skeleton height={320} />
      </div>
    );
  }

  const enrichment = l.attributes?.enrichment;
  const qualification = l.attributes?.qualification;
  const conversation = l.attributes?.conversation;
  const memory: string[] = l.attributes?.conversation_summary ?? [];
  const pendingDrafts = drafts.data?.data.filter((m) => m.status === "draft") ?? [];
  const otherMessages = drafts.data?.data.filter((m) => m.status !== "draft") ?? [];

  return (
    <div className="page">
      <Link href="/leads" className="btn btn-sm btn-ghost" style={{ width: "fit-content" }}>
        <ArrowLeft size={14} /> All leads
      </Link>

      <section className="glass hero">
        <div style={{ minWidth: 0 }}>
          <div className="hero-eyebrow">
            <StatusChip status={l.status} />
            {l.source && <span className="muted">via {humanize(l.source)}</span>}
          </div>
          <h2>{l.full_name}</h2>
          <p>
            {[l.title, l.company].filter(Boolean).join(" · ") || "No title or company yet"}
            {l.email && (
              <>
                <br />
                <span className="mono">{l.email}</span>
              </>
            )}
          </p>
          {writable && (
            <div className="hero-actions">
              <button
                className="btn btn-primary"
                onClick={runPipeline}
                disabled={busy || anyActive}
              >
                <Sparkles size={16} /> {anyActive ? "Agents working…" : "Run AI pipeline"}
              </button>
              <button className="btn" onClick={() => setLogOpen(true)}>
                <MessageSquarePlus size={16} /> Log interaction
              </button>
              <select
                className="select"
                style={{ width: 190, height: 40 }}
                value={l.status}
                onChange={(e) => changeStatus(e.target.value as LeadStatus)}
                aria-label="Lead status"
              >
                {LEAD_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {humanize(s)}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
        <LiquidGauge
          value={l.score ?? 0}
          loading={l.score === null}
          mode="score"
          caption="Lead score"
          size={170}
        />
      </section>

      <div className="grid grid-split">
        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">What the agents found</div>
              <div className="card-subtitle">
                {qualification
                  ? `Qualified ${timeAgo(qualification.qualified_at)} by ${qualification.engine}`
                  : "Run the pipeline to enrich and score this lead"}
              </div>
            </div>
          </div>
          {!enrichment && !qualification && !conversation ? (
            <EmptyState icon={Bot} title="No agent analysis yet">
              The pipeline enriches the profile, scores it with BANT evidence and drafts outreach.
            </EmptyState>
          ) : (
            <div style={{ display: "grid", gap: 20 }}>
              {enrichment && (
                <div className="kv-grid">
                  {[
                    ["Industry", enrichment.industry],
                    ["Seniority", humanize(enrichment.seniority)],
                    ["Department", humanize(enrichment.department)],
                    ["Persona", humanize(enrichment.persona)],
                    ["Company size", enrichment.company_size],
                    ["Business email", enrichment.is_business_email ? "Yes" : "No"],
                  ].map(([k, v]) => (
                    <div key={k}>
                      <span>{k}</span>
                      <b>{v || "—"}</b>
                    </div>
                  ))}
                </div>
              )}
              {qualification && (
                <div>
                  <div className="nav-label" style={{ padding: 0 }}>
                    BANT evidence · next action: {humanize(qualification.recommended_next_action)}
                  </div>
                  <BarList
                    items={(["budget", "authority", "need", "timeline"] as const).map((k) => ({
                      label: humanize(k),
                      value: qualification[k]?.score ?? 0,
                      display: `${qualification[k]?.score ?? 0}/25`,
                      sublabel:
                        qualification[k]?.evidence !== "none"
                          ? qualification[k]?.evidence
                          : undefined,
                    }))}
                  />
                  <ul className="insight-list" style={{ marginTop: 14 }}>
                    {(qualification.reasons ?? []).map((r: string) => (
                      <li key={r}>
                        <Check size={14} style={{ color: "var(--good-text)" }} /> {r}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {conversation && (
                <div>
                  <div className="nav-label" style={{ padding: 0 }}>
                    Latest message · {humanize(conversation.intent)} · urgency{" "}
                    {conversation.urgency} · sentiment {conversation.sentiment > 0 ? "+" : ""}
                    {conversation.sentiment}
                  </div>
                  <p style={{ fontSize: 13.5 }}>{conversation.summary}</p>
                  <ul className="insight-list" style={{ marginTop: 10 }}>
                    {(conversation.questions ?? []).map((q: string) => (
                      <li key={q}>
                        <Eye size={14} style={{ color: "#7dd3fc" }} /> {q}
                      </li>
                    ))}
                    {(conversation.objections ?? []).map((o: string) => (
                      <li key={o}>
                        <TriangleAlert size={14} style={{ color: "var(--warning-text)" }} /> {o}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {memory.length > 0 && (
                <div>
                  <div className="nav-label" style={{ padding: 0 }}>
                    Conversation memory
                  </div>
                  <ul className="insight-list">
                    {memory.slice(-5).map((m) => (
                      <li key={m}>• {m}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </section>

        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Agent activity</div>
              <div className="card-subtitle">
                {anyActive
                  ? "Live — updating every few seconds"
                  : "Pipelines and analyses for this lead"}
              </div>
            </div>
          </div>
          {tasks.data && tasks.data.data.length === 0 ? (
            <p className="card-subtitle">No agent runs yet.</p>
          ) : (
            <div className="infra-list">
              {tasks.data?.data.map((t) => (
                <button
                  key={t.id}
                  className="infra-row"
                  style={{
                    cursor: "pointer",
                    textAlign: "left",
                    color: "inherit",
                    font: "inherit",
                  }}
                  onClick={() => setOpenTask(t.id)}
                >
                  <span
                    className="service-icon"
                    style={{ width: 34, height: 34, borderRadius: 11 }}
                  >
                    <Bot size={15} />
                  </span>
                  <div className="grow">
                    <div className="name">{humanize(t.agent_type)}</div>
                    <div className="sub">{timeAgo(t.created_at)}</div>
                  </div>
                  <StatusChip status={t.status} />
                </button>
              ))}
            </div>
          )}
        </section>
      </div>

      {(pendingDrafts.length > 0 || otherMessages.length > 0) && (
        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Outreach</div>
              <div className="card-subtitle">
                Agent drafts need your approval before anything is sent
              </div>
            </div>
          </div>
          <div className="grid grid-2">
            {[...pendingDrafts, ...otherMessages].map((m) => (
              <div key={m.id} className="deal-card">
                <div className="toolbar">
                  <b style={{ fontSize: 13.5 }}>{m.subject || humanize(m.purpose)}</b>
                  <StatusChip status={m.status} />
                </div>
                <div className="message-body">{m.body}</div>
                {m.error && <ErrorAlert error={m.error} />}
                {writable && (m.status === "draft" || m.status === "failed") && (
                  <div className="toolbar-group">
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={() => messageAction(m.id, "approve")}
                    >
                      <Send size={13} /> Approve &amp; send
                    </button>
                    <button
                      className="btn btn-sm btn-ghost"
                      onClick={() => messageAction(m.id, "discard")}
                    >
                      <Trash2 size={13} /> Discard
                    </button>
                  </div>
                )}
                {m.sent_at && (
                  <span className="card-subtitle">Sent {formatDateTime(m.sent_at)}</span>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      <div className="grid grid-split">
        <section className="glass card">
          <div className="card-head">
            <div className="card-title">Timeline</div>
          </div>
          {timeline.data && timeline.data.length === 0 ? (
            <p className="card-subtitle">No interactions yet.</p>
          ) : (
            <ul className="timeline">
              {timeline.data?.map((i) => (
                <li
                  key={i.id}
                  style={{
                    ["--chip" as string]:
                      i.direction === "inbound"
                        ? "var(--series-1)"
                        : i.direction === "outbound"
                          ? "var(--series-3)"
                          : "rgba(255,255,255,0.3)",
                  }}
                >
                  <div>
                    <b>
                      {humanize(i.direction)} {i.channel}
                    </b>
                    {i.subject ? ` — ${i.subject}` : ""}
                  </div>
                  <div className="message-body" style={{ marginTop: 6, maxHeight: 160 }}>
                    {i.body}
                  </div>
                  <div className="when" style={{ marginTop: 4 }}>
                    {formatDateTime(i.occurred_at)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Agent context</div>
              <div className="card-subtitle">
                Exactly what agents read about this lead, within a size budget
              </div>
            </div>
            <button
              className="btn btn-sm"
              onClick={async () => setContext(await leadApi.context(orgId, id))}
            >
              <Eye size={13} /> {context ? "Refresh" : "Preview"}
            </button>
          </div>
          {context ? (
            <>
              <p className="card-subtitle" style={{ marginBottom: 10 }}>
                ~{context.token_estimate} tokens · {context.interactions_included}/
                {context.interactions_total} interactions
                {context.truncated ? " · trimmed to fit" : ""}
              </p>
              <pre className="message-body" style={{ maxHeight: 420 }}>
                {context.text}
              </pre>
            </>
          ) : (
            <p className="card-subtitle">
              Profile, earlier agent insights, conversation history and matching knowledge.
            </p>
          )}
        </section>
      </div>

      <Modal open={logOpen} title="Log interaction" onClose={() => setLogOpen(false)}>
        <form className="auth-form" onSubmit={onLog}>
          <div className="form-grid-2">
            <div className="field">
              <label htmlFor="i-channel">Channel</label>
              <select
                id="i-channel"
                className="select"
                value={log.channel}
                onChange={(e) => setLog((x) => ({ ...x, channel: e.target.value as Channel }))}
              >
                {CHANNELS.map((c) => (
                  <option key={c} value={c}>
                    {humanize(c)}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="i-direction">Direction</label>
              <select
                id="i-direction"
                className="select"
                value={log.direction}
                onChange={(e) => setLog((x) => ({ ...x, direction: e.target.value as Direction }))}
              >
                <option value="inbound">From the lead</option>
                <option value="outbound">To the lead</option>
                <option value="internal">Internal note</option>
              </select>
            </div>
          </div>
          <div className="field">
            <label htmlFor="i-subject">Subject</label>
            <input
              id="i-subject"
              className="input"
              value={log.subject}
              onChange={(e) => setLog((x) => ({ ...x, subject: e.target.value }))}
            />
          </div>
          <div className="field">
            <label htmlFor="i-body">Message</label>
            <textarea
              id="i-body"
              className="textarea"
              required
              value={log.body}
              onChange={(e) => setLog((x) => ({ ...x, body: e.target.value }))}
            />
          </div>
          {log.direction === "inbound" && (
            <label className="checkbox">
              <input
                type="checkbox"
                checked={analyze}
                onChange={(e) => setAnalyze(e.target.checked)}
              />
              Analyse with the conversation agent
            </label>
          )}
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setLogOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Save
            </button>
          </div>
        </form>
      </Modal>

      <TaskDetailModal
        orgId={orgId}
        taskId={openTask}
        onClose={() => {
          setOpenTask(null);
          void refreshAll();
        }}
        canAct={writable}
        onChanged={() => void refreshAll()}
      />
    </div>
  );
}
