"use client";

import { useState, type FormEvent } from "react";
import { Ban, Cable, Copy, KeyRound, Plus } from "lucide-react";
import { mcpApi, type McpKey, type McpKeyWithSecret, type McpScope } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { canManage, useSession } from "@/lib/session";
import { timeAgo } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { StatusChip } from "@/components/ui/StatusChip";
import { useToast } from "@/components/ui/Toaster";

const SCOPES: { scope: McpScope; label: string; description: string }[] = [
  {
    scope: "read",
    label: "Read-only",
    description: "Look up leads, deals and tasks, search knowledge, read revenue figures.",
  },
  {
    scope: "write",
    label: "Read-write",
    description:
      "Also update leads and deals, log interactions, draft messages and start agents. Drafts still wait in the outbox for approval.",
  },
];

type Client = "claude-code" | "claude-desktop";

function snippet(client: Client, endpoint: string, key: string): string {
  if (client === "claude-code") {
    return `claude mcp add --transport http cortexa ${endpoint} \\
  --header "Authorization: Bearer ${key}"`;
  }
  return JSON.stringify(
    {
      mcpServers: {
        cortexa: {
          command: "npx",
          args: ["-y", "mcp-remote", endpoint, "--header", `Authorization: Bearer ${key}`],
        },
      },
    },
    null,
    2
  );
}

export default function McpPage() {
  const { activeOrg } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const manager = canManage(activeOrg?.current_user_role);
  const keys = useAsync(orgId ? () => mcpApi.keys(orgId) : null, [orgId]);
  const info = useAsync(orgId ? () => mcpApi.info(orgId) : null, [orgId]);

  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [scope, setScope] = useState<McpScope>("read");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<McpKeyWithSecret | null>(null);
  const [client, setClient] = useState<Client>("claude-code");

  if (!orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState icon={Cable} title="No workspace selected" />
        </section>
      </div>
    );
  }

  const endpoint = info.data?.endpoint ?? "";

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Copied");
    } catch {
      toast.error("Could not copy. Select the text and copy it manually.");
    }
  };

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const created = await mcpApi.create(orgId, { name: name.trim(), scope });
      setOpen(false);
      setName("");
      setScope("read");
      setRevealed(created);
      await keys.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create key");
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (k: McpKey) => {
    if (!window.confirm(`Revoke "${k.name}"? Clients using it stop working immediately.`)) return;
    try {
      await mcpApi.revoke(orgId, k.id);
      toast.success(`${k.name} revoked`);
      await keys.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not revoke key");
    }
  };

  const toolsByScope = (s: McpScope) => info.data?.tools.filter((t) => t.scope === s) ?? [];

  return (
    <div className="page">
      <div className="toolbar">
        <p className="muted">
          Connect Claude Desktop, Claude Code, Cursor or any MCP client to this workspace. Each key
          works only inside {activeOrg?.name ?? "this workspace"} and every call it makes is
          recorded.
        </p>
        {manager && (
          <button className="btn btn-primary" onClick={() => setOpen(true)}>
            <Plus size={16} /> New key
          </button>
        )}
      </div>

      <section className="glass card" style={{ display: "grid", gap: 8 }}>
        <div className="card-title">Server endpoint</div>
        {info.loading && !info.data ? (
          <Skeleton height={20} />
        ) : (
          <div className="toolbar">
            <span className="mono" style={{ wordBreak: "break-all" }}>
              {endpoint}
            </span>
            {endpoint && (
              <button className="btn btn-sm" onClick={() => copy(endpoint)}>
                <Copy size={13} /> Copy
              </button>
            )}
          </div>
        )}
        <p className="card-subtitle">
          Streamable HTTP. Send the key as <span className="mono">Authorization: Bearer …</span>
        </p>
      </section>

      <ErrorAlert error={keys.error ?? info.error} />

      <section className="glass card">
        <div className="card-title" style={{ marginBottom: 12 }}>
          Access keys
        </div>
        {keys.loading && !keys.data ? (
          <Skeleton height={120} />
        ) : keys.data && keys.data.length === 0 ? (
          <EmptyState icon={KeyRound} title="No access keys yet">
            {manager
              ? "Create a key, then paste the setup command into your AI client."
              : "Ask a workspace owner or admin to create one."}
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Access</th>
                  <th>Key</th>
                  <th>Last used</th>
                  <th>Calls</th>
                  <th>Status</th>
                  {manager && <th aria-label="Actions" />}
                </tr>
              </thead>
              <tbody>
                {keys.data?.map((k) => (
                  <tr key={k.id}>
                    <td>{k.name}</td>
                    <td>
                      <span className={`chip chip-${k.scope === "write" ? "warning" : "info"}`}>
                        {k.scope === "write" ? "Read-write" : "Read-only"}
                      </span>
                    </td>
                    <td className="mono">{k.key_prefix}…</td>
                    <td>{k.last_used_at ? timeAgo(k.last_used_at) : "Never"}</td>
                    <td>{k.call_count}</td>
                    <td>
                      <StatusChip
                        status={k.is_active ? "active" : "revoked"}
                        label={k.is_active ? "Active" : "Revoked"}
                      />
                    </td>
                    {manager && (
                      <td>
                        {k.is_active && (
                          <button
                            className="btn btn-sm btn-ghost"
                            onClick={() => revoke(k)}
                            aria-label={`Revoke ${k.name}`}
                          >
                            <Ban size={13} /> Revoke
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {info.data && (
        <div className="grid grid-2">
          {SCOPES.map((s) => (
            <section key={s.scope} className="glass card" style={{ display: "grid", gap: 10 }}>
              <div>
                <div className="card-title">
                  {s.scope === "read" ? "Every key" : "Read-write keys also get"}
                </div>
                <div className="card-subtitle">{s.description}</div>
              </div>
              {toolsByScope(s.scope).map((t) => (
                <div key={t.name}>
                  <span className="mono">{t.name}</span>
                  <div className="card-subtitle">{t.description}</div>
                </div>
              ))}
            </section>
          ))}
        </div>
      )}

      <Modal open={open} title="New MCP access key" onClose={() => setOpen(false)}>
        <form className="auth-form" onSubmit={onCreate}>
          <div className="field">
            <label htmlFor="mcp-name">Name</label>
            <input
              id="mcp-name"
              className="input"
              placeholder="e.g. Olivia's Claude Desktop"
              value={name}
              required
              maxLength={120}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="grid grid-2" style={{ gap: 10 }}>
            {SCOPES.map((s) => (
              <button
                type="button"
                key={s.scope}
                className="deal-card"
                style={{
                  cursor: "pointer",
                  textAlign: "left",
                  color: "inherit",
                  font: "inherit",
                  borderColor: scope === s.scope ? "rgba(124,92,255,0.8)" : undefined,
                  boxShadow: scope === s.scope ? "0 0 0 1px rgba(124,92,255,0.6)" : undefined,
                }}
                onClick={() => setScope(s.scope)}
                aria-pressed={scope === s.scope}
              >
                <b style={{ fontSize: 13 }}>{s.label}</b>
                <span className="card-subtitle">{s.description}</span>
              </button>
            ))}
          </div>
          <ErrorAlert error={error} />
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>
              Create key
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={!!revealed}
        wide
        title="Save your access key"
        description="This is the only time it will be shown. Anyone with it can act in this workspace."
        onClose={() => setRevealed(null)}
      >
        {revealed && (
          <div className="auth-form">
            <div className="toolbar">
              <div className="secret-box" style={{ flex: 1 }}>
                {revealed.key}
              </div>
              <button className="btn btn-sm" onClick={() => copy(revealed.key)}>
                <Copy size={13} /> Copy
              </button>
            </div>
            <div className="tabs" role="tablist" aria-label="MCP client">
              {(
                [
                  ["claude-code", "Claude Code"],
                  ["claude-desktop", "Claude Desktop"],
                ] as [Client, string][]
              ).map(([id, label]) => (
                <button
                  key={id}
                  role="tab"
                  aria-selected={client === id}
                  onClick={() => setClient(id)}
                >
                  {label}
                </button>
              ))}
            </div>
            <p className="card-subtitle">
              {client === "claude-code"
                ? "Run this in a terminal:"
                : "Add this to claude_desktop_config.json (Settings → Developer → Edit Config), then restart Claude Desktop:"}
            </p>
            <pre className="code-block">{snippet(client, endpoint, revealed.key)}</pre>
            <div className="modal-actions">
              <button className="btn" onClick={() => copy(snippet(client, endpoint, revealed.key))}>
                <Copy size={13} /> Copy setup
              </button>
              <button className="btn btn-primary" onClick={() => setRevealed(null)}>
                I&apos;ve saved it
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
