"use client";

import { useState, type FormEvent } from "react";
import { BookOpen, FileText, MessageCircleQuestion, Plus, Search, Trash2 } from "lucide-react";
import { knowledgeApi, type AskResponse } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { canWrite, useSession } from "@/lib/session";
import { timeAgo } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal, Skeleton, StatTile } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/Toaster";

export default function KnowledgePage() {
  const { activeOrg } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const writable = canWrite(activeOrg?.current_user_role);

  const docs = useAsync(orgId ? () => knowledgeApi.list(orgId) : null, [orgId]);
  const stats = useAsync(orgId ? () => knowledgeApi.stats(orgId) : null, [orgId]);

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<AskResponse | null>(null);
  const [askError, setAskError] = useState<string | null>(null);

  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState icon={BookOpen} title="No workspace selected" />
        </section>
      </div>
    );
  }

  const onAsk = async (e: FormEvent) => {
    e.preventDefault();
    setAsking(true);
    setAskError(null);
    try {
      setAnswer(await knowledgeApi.ask(orgId, question.trim()));
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "Could not answer");
    } finally {
      setAsking(false);
    }
  };

  const onAdd = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const doc = await knowledgeApi.add(orgId, title.trim(), content);
      toast.success(
        `Indexed “${doc.title}” in ${doc.chunk_count} passage${doc.chunk_count === 1 ? "" : "s"}`
      );
      setOpen(false);
      setTitle("");
      setContent("");
      await Promise.all([docs.reload(), stats.reload()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add document");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    try {
      await knowledgeApi.remove(orgId, id);
      await Promise.all([docs.reload(), stats.reload()]);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete");
    }
  };

  return (
    <div className="page">
      <div className="grid grid-3 stagger">
        <StatTile
          icon={FileText}
          label="Documents"
          value={stats.data?.documents ?? "—"}
          foot="Product docs, pricing, FAQs, case studies"
          gradient="linear-gradient(135deg,#7c5cff,#4f46e5)"
          glow="rgba(124,92,255,0.8)"
        />
        <StatTile
          icon={Search}
          label="Indexed passages"
          value={stats.data?.chunks ?? "—"}
          foot="Sentence-aligned chunks with overlap"
          gradient="linear-gradient(135deg,#22d3ee,#0284c7)"
          glow="rgba(34,211,238,0.7)"
        />
        <StatTile
          icon={BookOpen}
          label="Embedder"
          value={<span style={{ fontSize: 20 }}>{stats.data?.embedder ?? "—"}</span>}
          foot="Lexical feature hashing; vectors served by pgvector"
          gradient="linear-gradient(135deg,#f472b6,#be185d)"
          glow="rgba(244,114,182,0.7)"
        />
      </div>

      <section className="glass card">
        <div className="card-head">
          <div>
            <div className="card-title">Ask the knowledge base</div>
            <div className="card-subtitle">
              The same retrieval the follow-up agent uses, with cited sources
            </div>
          </div>
        </div>
        <form
          className="form-row"
          style={{ gridTemplateColumns: "minmax(0,1fr) auto" }}
          onSubmit={onAsk}
        >
          <div className="input-wrap">
            <MessageCircleQuestion size={16} />
            <input
              className="input"
              placeholder="e.g. How much does the Pro plan cost per seat?"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              minLength={3}
              required
              aria-label="Question"
            />
          </div>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={asking}
            style={{ height: 44 }}
          >
            {asking ? "Searching…" : "Ask"}
          </button>
        </form>
        <div style={{ marginTop: 14 }}>
          <ErrorAlert error={askError} />
        </div>
        {answer && (
          <div style={{ display: "grid", gap: 12, marginTop: 6 }}>
            <div className={`alert ${answer.answerable ? "alert-info" : "alert-error"}`}>
              <span>
                {answer.answer}
                <br />
                <small className="muted">Answered by {answer.engine}</small>
              </span>
            </div>
            {answer.citations.map((c, i) => (
              <div key={c.chunk_id} className="deal-card">
                <div className="toolbar">
                  <b style={{ fontSize: 13 }}>
                    [{i + 1}] {c.document_title}
                  </b>
                  <span className="mono">similarity {c.score.toFixed(2)}</span>
                </div>
                <p className="card-subtitle">{c.content}</p>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="glass card">
        <div className="card-head">
          <div>
            <div className="card-title">Documents</div>
            <div className="card-subtitle">
              Agents retrieve passages from these when writing outreach
            </div>
          </div>
          {writable && (
            <button className="btn btn-primary btn-sm" onClick={() => setOpen(true)}>
              <Plus size={14} /> Add document
            </button>
          )}
        </div>
        <ErrorAlert error={docs.error} />
        {docs.loading && !docs.data ? (
          <Skeleton height={120} />
        ) : docs.data && docs.data.data.length === 0 ? (
          <EmptyState icon={BookOpen} title="No documents yet">
            Add pricing, product and security information so agents can answer prospects accurately.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Title</th>
                  <th>Passages</th>
                  <th>Source</th>
                  <th>Added</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {docs.data?.data.map((d) => (
                  <tr key={d.id}>
                    <td style={{ fontWeight: 650 }}>{d.title}</td>
                    <td className="mono">{d.chunk_count}</td>
                    <td className="muted">{d.source}</td>
                    <td className="muted">{timeAgo(d.created_at)}</td>
                    <td style={{ textAlign: "right" }}>
                      {writable && (
                        <button
                          className="btn btn-sm btn-ghost"
                          onClick={() => remove(d.id)}
                          aria-label={`Delete ${d.title}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <Modal
        open={open}
        wide
        title="Add document"
        description="Text is split into passages and embedded for retrieval."
        onClose={() => setOpen(false)}
      >
        <form className="auth-form" onSubmit={onAdd}>
          <div className="field">
            <label htmlFor="k-title">Title</label>
            <input
              id="k-title"
              className="input"
              required
              maxLength={255}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              autoFocus
            />
          </div>
          <div className="field">
            <label htmlFor="k-content">Content</label>
            <textarea
              id="k-content"
              className="textarea"
              style={{ minHeight: 260 }}
              required
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="Paste product documentation, pricing, FAQs…"
            />
          </div>
          <ErrorAlert error={error} />
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Indexing…" : "Add & index"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
