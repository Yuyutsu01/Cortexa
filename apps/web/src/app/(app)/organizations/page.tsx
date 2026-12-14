"use client";

import { useState, type FormEvent } from "react";
import { Building2, Check, Pencil, Plus } from "lucide-react";
import { orgApi, type OrgStatus, type OrganizationWithRole } from "@/lib/api";
import { canManage, useSession } from "@/lib/session";
import { hueFor, parseApiDate, ROLE_LABELS, slugify } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/Toaster";

const STATUS_BADGE: Record<OrgStatus, string> = {
  active: "badge badge-good",
  suspended: "badge badge-warning",
  archived: "badge",
};

export default function OrganizationsPage() {
  const { organizations, activeOrg, setActiveOrgId, refreshOrganizations } = useSession();
  const toast = useToast();

  const [createOpen, setCreateOpen] = useState(false);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [editing, setEditing] = useState<OrganizationWithRole | null>(null);
  const [editName, setEditName] = useState("");
  const [editStatus, setEditStatus] = useState<OrgStatus>("active");

  const openCreate = () => {
    setName("");
    setSlug("");
    setSlugTouched(false);
    setError(null);
    setCreateOpen(true);
  };

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const org = await orgApi.create(name.trim(), slug);
      await refreshOrganizations();
      setActiveOrgId(org.id);
      setCreateOpen(false);
      toast.success(`Workspace “${org.name}” created`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create workspace");
    } finally {
      setBusy(false);
    }
  };

  const openEdit = (org: OrganizationWithRole) => {
    setEditing(org);
    setEditName(org.name);
    setEditStatus(org.status);
    setError(null);
  };

  const onEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setBusy(true);
    setError(null);
    try {
      const patch: { name?: string; status?: OrgStatus } = {};
      if (editName.trim() !== editing.name) patch.name = editName.trim();
      if (editStatus !== editing.status) patch.status = editStatus;
      if (Object.keys(patch).length) await orgApi.update(editing.id, patch);
      await refreshOrganizations();
      setEditing(null);
      toast.success("Workspace updated");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update workspace");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <p className="muted">
          {organizations.length} workspace{organizations.length === 1 ? "" : "s"} · select one to
          make it active
        </p>
        <button className="btn btn-primary" onClick={openCreate}>
          <Plus size={16} /> New workspace
        </button>
      </div>

      {organizations.length === 0 ? (
        <section className="glass card">
          <EmptyState
            icon={Building2}
            title="Create your first workspace"
            action={
              <button className="btn btn-primary" onClick={openCreate} style={{ marginTop: 8 }}>
                <Plus size={16} /> New workspace
              </button>
            }
          >
            Workspaces are isolated tenants with their own members, roles and audit trail.
          </EmptyState>
        </section>
      ) : (
        <div className="grid grid-3 stagger">
          {organizations.map((org) => {
            const selected = org.id === activeOrg?.id;
            return (
              <div
                key={org.id}
                className={`glass glass-interactive org-card${selected ? " selected" : ""}`}
                role="button"
                tabIndex={0}
                aria-pressed={selected}
                onClick={() => setActiveOrgId(org.id)}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setActiveOrgId(org.id)}
              >
                <div className="org-card-head">
                  <div className="org-logo" style={{ ["--hue" as string]: hueFor(org.slug) }}>
                    {org.name[0]?.toUpperCase()}
                  </div>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div
                      className="card-title"
                      style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}
                    >
                      {org.name}
                    </div>
                    <div className="mono">/{org.slug}</div>
                  </div>
                  {selected && (
                    <span className="badge badge-accent">
                      <Check size={12} /> Active
                    </span>
                  )}
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <span className={STATUS_BADGE[org.status]}>{org.status}</span>
                  <span className="badge">{ROLE_LABELS[org.current_user_role]}</span>
                </div>
                <div className="org-card-foot">
                  <span>Created {parseApiDate(org.created_at).toLocaleDateString()}</span>
                  {canManage(org.current_user_role) && (
                    <button
                      className="btn btn-sm"
                      onClick={(e) => {
                        e.stopPropagation();
                        openEdit(org);
                      }}
                    >
                      <Pencil size={13} /> Edit
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={createOpen}
        title="New workspace"
        description="You'll be the Owner of this workspace."
        onClose={() => setCreateOpen(false)}
      >
        <form className="auth-form" onSubmit={onCreate}>
          <div className="field">
            <label htmlFor="org-name">Name</label>
            <input
              id="org-name"
              className="input"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                if (!slugTouched) setSlug(slugify(e.target.value));
              }}
              placeholder="Acme Sales"
              minLength={2}
              maxLength={150}
              required
              autoFocus
            />
          </div>
          <div className="field">
            <label htmlFor="org-slug">URL slug</label>
            <input
              id="org-slug"
              className="input"
              value={slug}
              onChange={(e) => {
                setSlugTouched(true);
                setSlug(e.target.value.toLowerCase());
              }}
              placeholder="acme-sales"
              pattern="[a-z0-9-]+"
              minLength={2}
              maxLength={100}
              required
            />
            <span className="field-hint">Lowercase letters, numbers and dashes.</span>
          </div>
          <ErrorAlert error={error} />
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Creating…" : "Create workspace"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={!!editing}
        title="Edit workspace"
        description={editing ? `/${editing.slug}` : undefined}
        onClose={() => setEditing(null)}
      >
        <form className="auth-form" onSubmit={onEdit}>
          <div className="field">
            <label htmlFor="edit-name">Name</label>
            <input
              id="edit-name"
              className="input"
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              minLength={2}
              maxLength={150}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="edit-status">Status</label>
            <select
              id="edit-status"
              className="select"
              value={editStatus}
              onChange={(e) => setEditStatus(e.target.value as OrgStatus)}
            >
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
              <option value="archived">Archived</option>
            </select>
          </div>
          <ErrorAlert error={error} />
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setEditing(null)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Saving…" : "Save changes"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
