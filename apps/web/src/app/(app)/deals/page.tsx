"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Handshake, Plus, Trash2 } from "lucide-react";
import { DEAL_STAGES, dealApi, type Deal, type DealStage } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { canWrite, useSession } from "@/lib/session";
import { humanize, money, parseApiDate } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/Toaster";

export default function DealsPage() {
  const { activeOrg } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const writable = canWrite(activeOrg?.current_user_role);
  const deals = useAsync(orgId ? () => dealApi.list(orgId) : null, [orgId]);

  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    name: "",
    amount: "",
    stage: "prospecting" as DealStage,
    close: "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!activeOrg || !orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState icon={Handshake} title="No workspace selected">
            <Link href="/organizations">Choose a workspace</Link> to see its pipeline.
          </EmptyState>
        </section>
      </div>
    );
  }

  const byStage = (stage: DealStage): Deal[] => (deals.data ?? []).filter((d) => d.stage === stage);
  const currency = deals.data?.[0]?.currency ?? "USD";

  const move = async (deal: Deal, stage: DealStage) => {
    try {
      await dealApi.update(orgId, deal.id, { stage });
      toast.success(`${deal.name} → ${humanize(stage)}`);
      await deals.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not move deal");
    }
  };

  const remove = async (deal: Deal) => {
    try {
      await dealApi.remove(orgId, deal.id);
      await deals.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete deal");
    }
  };

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await dealApi.create(orgId, {
        name: form.name.trim(),
        amount: form.amount || "0",
        stage: form.stage,
        expected_close_date: form.close || null,
      });
      setOpen(false);
      setForm({ name: "", amount: "", stage: "prospecting", close: "" });
      toast.success("Deal created");
      await deals.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create deal");
    } finally {
      setBusy(false);
    }
  };

  const open_total = (deals.data ?? [])
    .filter((d) => d.stage !== "won" && d.stage !== "lost")
    .reduce((s, d) => s + Number(d.amount), 0);

  return (
    <div className="page">
      <div className="toolbar">
        <p className="muted">
          {deals.data
            ? `${deals.data.length} deals · ${money(open_total, currency)} open pipeline`
            : "Loading pipeline…"}
        </p>
        {writable && (
          <button className="btn btn-primary" onClick={() => setOpen(true)}>
            <Plus size={16} /> New deal
          </button>
        )}
      </div>

      <ErrorAlert error={deals.error} />
      {deals.loading && !deals.data ? (
        <Skeleton height={360} />
      ) : (
        <div className="kanban">
          {DEAL_STAGES.map((stage) => {
            const items = byStage(stage);
            const total = items.reduce((s, d) => s + Number(d.amount), 0);
            return (
              <section
                key={stage}
                className="glass kanban-col"
                aria-label={`${humanize(stage)} deals`}
              >
                <div className="kanban-head">
                  <b>{humanize(stage)}</b>
                  <span>
                    {items.length} · {money(total, currency)}
                  </span>
                </div>
                {items.length === 0 && <p className="card-subtitle">No deals</p>}
                {items.map((deal) => (
                  <article key={deal.id} className="deal-card">
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                      <b style={{ fontSize: 13.5 }}>{deal.name}</b>
                      {writable && (
                        <button
                          className="btn btn-ghost icon-btn btn-sm"
                          style={{ width: 26, height: 26 }}
                          onClick={() => remove(deal)}
                          aria-label={`Delete ${deal.name}`}
                        >
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>
                    <div className="amount">{money(deal.amount, deal.currency)}</div>
                    <div className="card-subtitle">
                      {deal.probability}% probability
                      {deal.expected_close_date
                        ? ` · closes ${parseApiDate(deal.expected_close_date).toLocaleDateString()}`
                        : ""}
                    </div>
                    {deal.lead_id && (
                      <Link
                        href={`/leads/${deal.lead_id}`}
                        className="card-subtitle"
                        style={{ textDecoration: "underline" }}
                      >
                        View lead
                      </Link>
                    )}
                    {writable && (
                      <select
                        className="select select-sm"
                        value={deal.stage}
                        onChange={(e) => move(deal, e.target.value as DealStage)}
                        aria-label={`Stage for ${deal.name}`}
                      >
                        {DEAL_STAGES.map((s) => (
                          <option key={s} value={s}>
                            {humanize(s)}
                          </option>
                        ))}
                      </select>
                    )}
                  </article>
                ))}
              </section>
            );
          })}
        </div>
      )}

      <Modal open={open} title="New deal" onClose={() => setOpen(false)}>
        <form className="auth-form" onSubmit={onCreate}>
          <div className="field">
            <label htmlFor="d-name">Name</label>
            <input
              id="d-name"
              className="input"
              required
              autoFocus
              maxLength={200}
              value={form.name}
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
            />
          </div>
          <div className="form-grid-2">
            <div className="field">
              <label htmlFor="d-amount">Amount (USD)</label>
              <input
                id="d-amount"
                className="input"
                type="number"
                min="0"
                step="0.01"
                value={form.amount}
                onChange={(e) => setForm((f) => ({ ...f, amount: e.target.value }))}
              />
            </div>
            <div className="field">
              <label htmlFor="d-stage">Stage</label>
              <select
                id="d-stage"
                className="select"
                value={form.stage}
                onChange={(e) => setForm((f) => ({ ...f, stage: e.target.value as DealStage }))}
              >
                {DEAL_STAGES.map((s) => (
                  <option key={s} value={s}>
                    {humanize(s)}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="field">
            <label htmlFor="d-close">Expected close</label>
            <input
              id="d-close"
              className="input"
              type="date"
              value={form.close}
              onChange={(e) => setForm((f) => ({ ...f, close: e.target.value }))}
            />
          </div>
          <ErrorAlert error={error} />
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Create deal
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
