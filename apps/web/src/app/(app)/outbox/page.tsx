"use client";

import Link from "next/link";
import { useState } from "react";
import { Inbox, Pencil, Send, Trash2 } from "lucide-react";
import { outboxApi, type MessageStatus, type OutboundMessage } from "@/lib/api";
import { useAsync, useInterval } from "@/lib/hooks";
import { canWrite, useSession } from "@/lib/session";
import { formatDateTime, humanize, timeAgo } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { StatusChip } from "@/components/ui/StatusChip";
import { useToast } from "@/components/ui/Toaster";

const TABS: { key: MessageStatus | ""; label: string }[] = [
  { key: "draft", label: "Needs approval" },
  { key: "approved", label: "Sending" },
  { key: "sent", label: "Sent" },
  { key: "failed", label: "Failed" },
  { key: "", label: "All" },
];

export default function OutboxPage() {
  const { activeOrg } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const writable = canWrite(activeOrg?.current_user_role);
  const [tab, setTab] = useState<MessageStatus | "">("draft");
  const messages = useAsync(orgId ? () => outboxApi.list(orgId, tab) : null, [orgId, tab]);
  const sending = !!messages.data?.data.some((m) => m.status === "approved");
  useInterval(() => void messages.reload(), 2500, sending);

  const [editing, setEditing] = useState<OutboundMessage | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");

  if (!orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState icon={Inbox} title="No workspace selected" />
        </section>
      </div>
    );
  }

  const act = async (m: OutboundMessage, kind: "approve" | "discard") => {
    try {
      await (kind === "approve" ? outboxApi.approve(orgId, m.id) : outboxApi.discard(orgId, m.id));
      toast.success(kind === "approve" ? "Approved — delivery queued" : "Draft discarded");
      await messages.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Action failed");
    }
  };

  const save = async () => {
    if (!editing) return;
    try {
      await outboxApi.edit(orgId, editing.id, { subject, body });
      toast.success("Draft updated");
      setEditing(null);
      await messages.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save");
    }
  };

  return (
    <div className="page">
      <div className="toolbar">
        <div className="tabs" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.label}
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>
        <p className="muted" style={{ fontSize: 12.5 }}>
          Agents only draft. Nothing reaches a customer until someone approves it.
        </p>
      </div>

      <ErrorAlert error={messages.error} />
      {messages.loading && !messages.data ? (
        <Skeleton height={240} />
      ) : messages.data && messages.data.data.length === 0 ? (
        <section className="glass card">
          <EmptyState
            icon={Inbox}
            title={tab === "draft" ? "Nothing waiting for approval" : "No messages"}
          >
            Follow-up and meeting agents put their drafts here.
          </EmptyState>
        </section>
      ) : (
        <div className="grid grid-2 stagger">
          {messages.data?.data.map((m) => (
            <section key={m.id} className="glass card" style={{ display: "grid", gap: 12 }}>
              <div className="toolbar">
                <div style={{ minWidth: 0 }}>
                  <div className="card-title">{m.subject || "(no subject)"}</div>
                  <div className="card-subtitle">
                    {humanize(m.purpose)} · {m.channel} to {m.to_address || "—"} ·{" "}
                    {timeAgo(m.created_at)}
                  </div>
                </div>
                <StatusChip status={m.status} />
              </div>
              <div className="message-body">{m.body}</div>
              {m.error && <ErrorAlert error={m.error} />}
              {m.sent_at && (
                <p className="card-subtitle">
                  Sent {formatDateTime(m.sent_at)} via{" "}
                  {String(m.delivery?.integration ?? m.delivery?.adapter ?? "channel")}
                </p>
              )}
              <div className="toolbar">
                {m.lead_id ? (
                  <Link href={`/leads/${m.lead_id}`} className="btn btn-sm btn-ghost">
                    View lead
                  </Link>
                ) : (
                  <span />
                )}
                {writable && (m.status === "draft" || m.status === "failed") && (
                  <div className="toolbar-group">
                    {m.status === "draft" && (
                      <button
                        className="btn btn-sm"
                        onClick={() => {
                          setEditing(m);
                          setSubject(m.subject ?? "");
                          setBody(m.body);
                        }}
                      >
                        <Pencil size={13} /> Edit
                      </button>
                    )}
                    <button className="btn btn-sm btn-ghost" onClick={() => act(m, "discard")}>
                      <Trash2 size={13} /> Discard
                    </button>
                    <button className="btn btn-sm btn-primary" onClick={() => act(m, "approve")}>
                      <Send size={13} /> {m.status === "failed" ? "Retry send" : "Approve & send"}
                    </button>
                  </div>
                )}
              </div>
            </section>
          ))}
        </div>
      )}

      <Modal open={!!editing} wide title="Edit draft" onClose={() => setEditing(null)}>
        <div className="auth-form">
          <div className="field">
            <label htmlFor="o-subject">Subject</label>
            <input
              id="o-subject"
              className="input"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="o-body">Body</label>
            <textarea
              id="o-body"
              className="textarea"
              style={{ minHeight: 260 }}
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
          </div>
          <div className="modal-actions">
            <button className="btn btn-ghost" onClick={() => setEditing(null)}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={save}>
              Save draft
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
