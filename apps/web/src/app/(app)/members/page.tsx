"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { ChevronLeft, ChevronRight, Mail, Trash2, UserPlus, Users } from "lucide-react";
import { memberApi, USER_ROLES, type Member, type UserRole } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { canManage, useSession } from "@/lib/session";
import { ROLE_LABELS, timeAgo } from "@/lib/format";
import { ROLE_COLORS } from "@/components/charts/RoleDistribution";
import { Avatar, EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/Toaster";

const PAGE_SIZE = 15;

export default function MembersPage() {
  const { user, activeOrg, refreshOrganizations } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const isManager = canManage(activeOrg?.current_user_role);

  const [page, setPage] = useState(1);
  const members = useAsync(orgId ? () => memberApi.list(orgId, page, PAGE_SIZE) : null, [
    orgId,
    page,
  ]);
  useEffect(() => setPage(1), [orgId]);

  const [email, setEmail] = useState("");
  const [role, setRole] = useState<UserRole>("member");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Member | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  if (!activeOrg || !orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState
            icon={Users}
            title="No workspace selected"
            action={
              <Link href="/organizations" className="btn btn-primary">
                Go to workspaces
              </Link>
            }
          >
            Members belong to a workspace. Create or select one first.
          </EmptyState>
        </section>
      </div>
    );
  }

  const onAdd = async (e: FormEvent) => {
    e.preventDefault();
    setAdding(true);
    setAddError(null);
    try {
      await memberApi.add(orgId, email.trim(), role);
      toast.success(`${email.trim()} added as ${ROLE_LABELS[role]}`);
      setEmail("");
      setRole("member");
      await members.reload();
    } catch (err) {
      setAddError(err instanceof Error ? err.message : "Could not add member");
    } finally {
      setAdding(false);
    }
  };

  const onRoleChange = async (m: Member, newRole: UserRole) => {
    setBusyId(m.user_id);
    try {
      await memberApi.updateRole(orgId, m.user_id, newRole);
      toast.success(`Role updated to ${ROLE_LABELS[newRole]}`);
      await members.reload();
      if (m.user_id === user?.id) await refreshOrganizations();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not update role");
    } finally {
      setBusyId(null);
    }
  };

  const onRemove = async () => {
    if (!removing) return;
    const target = removing;
    setBusyId(target.user_id);
    try {
      await memberApi.remove(orgId, target.user_id);
      toast.success(target.user_id === user?.id ? "You left the workspace" : "Member removed");
      setRemoving(null);
      if (target.user_id === user?.id) await refreshOrganizations();
      else await members.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not remove member");
    } finally {
      setBusyId(null);
    }
  };

  const meta = members.data?.pagination;

  return (
    <div className="page">
      {isManager && (
        <section className="glass card">
          <div className="card-head">
            <div>
              <div className="card-title">Add a teammate</div>
              <div className="card-subtitle">
                They need a Cortexa account first — then add them by email.
              </div>
            </div>
          </div>
          <form className="form-row" onSubmit={onAdd}>
            <div className="field">
              <label htmlFor="member-email">Email address</label>
              <div className="input-wrap">
                <Mail size={16} />
                <input
                  id="member-email"
                  className="input"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="teammate@company.com"
                  required
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="member-role">Role</label>
              <select
                id="member-role"
                className="select"
                value={role}
                onChange={(e) => setRole(e.target.value as UserRole)}
              >
                {USER_ROLES.map((r) => (
                  <option key={r} value={r}>
                    {ROLE_LABELS[r]}
                  </option>
                ))}
              </select>
            </div>
            <button
              className="btn btn-primary"
              type="submit"
              disabled={adding}
              style={{ height: 44 }}
            >
              <UserPlus size={16} /> {adding ? "Adding…" : "Add member"}
            </button>
          </form>
          {addError && (
            <div style={{ marginTop: 12 }}>
              <ErrorAlert error={addError} />
            </div>
          )}
        </section>
      )}

      <section className="glass card">
        <div className="card-head">
          <div>
            <div className="card-title">Members of {activeOrg.name}</div>
            <div className="card-subtitle">
              {meta ? `${meta.total_items} member${meta.total_items === 1 ? "" : "s"}` : "Loading…"}
            </div>
          </div>
        </div>

        <ErrorAlert error={members.error} />

        {members.loading && !members.data ? (
          <div style={{ display: "grid", gap: 12 }}>
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} height={44} />
            ))}
          </div>
        ) : members.data && members.data.data.length === 0 ? (
          <EmptyState icon={Users} title="No members" />
        ) : (
          members.data && (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Member</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th>Joined</th>
                    <th style={{ textAlign: "right" }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {members.data.data.map((m) => {
                    const isSelf = m.user_id === user?.id;
                    const canEditRole = isManager && !isSelf;
                    const canRemove = isManager || isSelf;
                    return (
                      <tr key={m.id}>
                        <td>
                          <div className="user-cell">
                            <Avatar name={m.user?.full_name} email={m.user?.email} />
                            <div style={{ minWidth: 0 }}>
                              <div className="name">
                                {m.user?.full_name || m.user?.email.split("@")[0] || "Unknown user"}
                                {isSelf && <span className="muted"> (you)</span>}
                              </div>
                              <div className="sub">{m.user?.email}</div>
                            </div>
                          </div>
                        </td>
                        <td>
                          {canEditRole ? (
                            <select
                              className="select select-sm"
                              value={m.role}
                              disabled={busyId === m.user_id}
                              onChange={(e) => onRoleChange(m, e.target.value as UserRole)}
                              aria-label={`Role for ${m.user?.email ?? "member"}`}
                              style={{ width: 120 }}
                            >
                              {USER_ROLES.map((r) => (
                                <option key={r} value={r}>
                                  {ROLE_LABELS[r]}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span
                              className="role-chip"
                              style={{ ["--chip-color" as string]: ROLE_COLORS[m.role] }}
                            >
                              <i />
                              {ROLE_LABELS[m.role]}
                            </span>
                          )}
                        </td>
                        <td>
                          <span className={`badge ${m.is_active ? "badge-good" : ""}`}>
                            <span className={`dot ${m.is_active ? "dot-good" : ""}`} />
                            {m.is_active ? "Active" : "Inactive"}
                          </span>
                        </td>
                        <td className="muted">{timeAgo(m.created_at)}</td>
                        <td style={{ textAlign: "right" }}>
                          {canRemove && (
                            <button
                              className="btn btn-sm btn-danger"
                              onClick={() => setRemoving(m)}
                              disabled={busyId === m.user_id}
                            >
                              <Trash2 size={13} /> {isSelf ? "Leave" : "Remove"}
                            </button>
                          )}
                        </td>
                      </tr>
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

      <Modal
        open={!!removing}
        title={removing?.user_id === user?.id ? "Leave workspace?" : "Remove member?"}
        description={
          removing?.user_id === user?.id
            ? `You will lose access to ${activeOrg.name}.`
            : `${removing?.user?.email ?? "This member"} will lose access to ${activeOrg.name}.`
        }
        onClose={() => setRemoving(null)}
      >
        <div className="modal-actions" style={{ marginTop: 0 }}>
          <button className="btn btn-ghost" onClick={() => setRemoving(null)}>
            Cancel
          </button>
          <button className="btn btn-danger" onClick={onRemove} disabled={busyId !== null}>
            <Trash2 size={14} /> {removing?.user_id === user?.id ? "Leave" : "Remove"}
          </button>
        </div>
      </Modal>
    </div>
  );
}
