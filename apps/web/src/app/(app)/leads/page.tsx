"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { ChevronLeft, ChevronRight, Plus, Search, Sparkles, Target } from "lucide-react";
import { LEAD_STATUSES, leadApi, type LeadStatus } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { canWrite, useSession } from "@/lib/session";
import { humanize, timeAgo } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { StatusChip } from "@/components/ui/StatusChip";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { useToast } from "@/components/ui/Toaster";

const PAGE_SIZE = 20;

export default function LeadsPage() {
  const { activeOrg } = useSession();
  const router = useRouter();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const writable = canWrite(activeOrg?.current_user_role);

  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<LeadStatus | "">("");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [sortBy, setSortBy] = useState("created_at");

  useEffect(() => {
    const t = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);
  useEffect(() => setPage(1), [orgId, status, query, sortBy]);

  const leads = useAsync(
    orgId
      ? () => leadApi.list(orgId, { page, pageSize: PAGE_SIZE, status, q: query, sortBy })
      : null,
    [orgId, page, status, query, sortBy]
  );

  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ full_name: "", email: "", company: "", title: "", notes: "" });
  const [runPipeline, setRunPipeline] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!activeOrg || !orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState
            icon={Target}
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

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const lead = await leadApi.create(orgId, {
        full_name: form.full_name.trim(),
        email: form.email.trim() || null,
        company: form.company.trim() || null,
        title: form.title.trim() || null,
        notes: form.notes.trim() || null,
        source: "manual",
        run_pipeline: runPipeline,
      });
      toast.success(runPipeline ? "Lead created — AI pipeline started" : "Lead created");
      setOpen(false);
      setForm({ full_name: "", email: "", company: "", title: "", notes: "" });
      router.push(`/leads/${lead.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create lead");
    } finally {
      setBusy(false);
    }
  };

  const meta = leads.data?.pagination;
  const field = (key: keyof typeof form) => ({
    value: form[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setForm((f) => ({ ...f, [key]: e.target.value })),
  });

  return (
    <div className="page">
      <div className="toolbar">
        <div className="toolbar-group">
          <div className="input-wrap" style={{ width: 280 }}>
            <Search size={16} />
            <input
              className="input"
              placeholder="Search name, email or company"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search leads"
            />
          </div>
          <select
            className="select"
            style={{ width: 180 }}
            value={status}
            onChange={(e) => setStatus(e.target.value as LeadStatus | "")}
            aria-label="Filter by status"
          >
            <option value="">All statuses</option>
            {LEAD_STATUSES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </select>
          <select
            className="select"
            style={{ width: 170 }}
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            aria-label="Sort by"
          >
            <option value="created_at">Newest first</option>
            <option value="score">Highest score</option>
            <option value="updated_at">Recently updated</option>
          </select>
        </div>
        {writable && (
          <button className="btn btn-primary" onClick={() => setOpen(true)}>
            <Plus size={16} /> New lead
          </button>
        )}
      </div>

      <section className="glass card">
        <div className="card-head">
          <div>
            <div className="card-title">Leads</div>
            <div className="card-subtitle">
              {meta ? `${meta.total_items} lead${meta.total_items === 1 ? "" : "s"}` : "Loading…"} ·
              click a lead to see what the agents found
            </div>
          </div>
        </div>
        <ErrorAlert error={leads.error} />
        {leads.loading && !leads.data ? (
          <div style={{ display: "grid", gap: 10 }}>
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} height={42} />
            ))}
          </div>
        ) : leads.data && leads.data.data.length === 0 ? (
          <EmptyState
            icon={Target}
            title={query || status ? "No matching leads" : "No leads yet"}
            action={
              writable && !query && !status ? (
                <button className="btn btn-primary" onClick={() => setOpen(true)}>
                  <Plus size={16} /> Add your first lead
                </button>
              ) : undefined
            }
          >
            Leads also arrive automatically through inbound webhook integrations.
          </EmptyState>
        ) : (
          leads.data && (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Lead</th>
                    <th>Company</th>
                    <th>Status</th>
                    <th>Score</th>
                    <th>Source</th>
                    <th>Added</th>
                  </tr>
                </thead>
                <tbody>
                  {leads.data.data.map((lead) => (
                    <tr
                      key={lead.id}
                      className="link-row"
                      onClick={() => router.push(`/leads/${lead.id}`)}
                    >
                      <td>
                        <Link href={`/leads/${lead.id}`} onClick={(e) => e.stopPropagation()}>
                          <div className="user-cell">
                            <div style={{ minWidth: 0 }}>
                              <div className="name">{lead.full_name}</div>
                              <div className="sub">{lead.title || lead.email || "—"}</div>
                            </div>
                          </div>
                        </Link>
                      </td>
                      <td>{lead.company || <span className="muted">—</span>}</td>
                      <td>
                        <StatusChip status={lead.status} />
                      </td>
                      <td>
                        <ScoreBar score={lead.score} />
                      </td>
                      <td className="muted">{humanize(lead.source)}</td>
                      <td className="muted">{timeAgo(lead.created_at)}</td>
                    </tr>
                  ))}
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

      <Modal
        open={open}
        title="New lead"
        description="Add a prospect to this workspace."
        onClose={() => setOpen(false)}
      >
        <form className="auth-form" onSubmit={onCreate}>
          <div className="form-grid-2">
            <div className="field">
              <label htmlFor="l-name">Full name</label>
              <input
                id="l-name"
                className="input"
                required
                maxLength={150}
                autoFocus
                {...field("full_name")}
              />
            </div>
            <div className="field">
              <label htmlFor="l-email">Email</label>
              <input id="l-email" className="input" type="email" {...field("email")} />
            </div>
            <div className="field">
              <label htmlFor="l-company">Company</label>
              <input id="l-company" className="input" maxLength={150} {...field("company")} />
            </div>
            <div className="field">
              <label htmlFor="l-title">Job title</label>
              <input id="l-title" className="input" maxLength={150} {...field("title")} />
            </div>
          </div>
          <div className="field">
            <label htmlFor="l-notes">Notes</label>
            <textarea
              id="l-notes"
              className="textarea"
              placeholder="Context from a call, form fill or event — the agents use it when scoring."
              {...field("notes")}
            />
          </div>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={runPipeline}
              onChange={(e) => setRunPipeline(e.target.checked)}
            />
            <Sparkles size={14} /> Run the AI pipeline (enrich, qualify, draft outreach)
          </label>
          <ErrorAlert error={error} />
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Creating…" : "Create lead"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
