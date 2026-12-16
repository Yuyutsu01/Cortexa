"use client";

import { useState, type FormEvent } from "react";
import { KeyRound, Plug, Plus, Power, Trash2 } from "lucide-react";
import { integrationApi, type Integration, type IntegrationType } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { canManage, useSession } from "@/lib/session";
import { humanize, timeAgo } from "@/lib/format";
import { EmptyState, ErrorAlert, Modal, Skeleton } from "@/components/ui/primitives";
import { StatusChip } from "@/components/ui/StatusChip";
import { useToast } from "@/components/ui/Toaster";

const TYPES: {
  type: IntegrationType;
  label: string;
  description: string;
  fields: { key: string; label: string; secret?: boolean; placeholder?: string }[];
}[] = [
  {
    type: "inbound_webhook",
    label: "Inbound webhook",
    description: "Receive leads and messages from forms, chat widgets or your email provider.",
    fields: [],
  },
  {
    type: "email_smtp",
    label: "Email (SMTP)",
    description: "Send approved emails through your mail server.",
    fields: [
      { key: "host", label: "SMTP host", placeholder: "smtp.example.com" },
      { key: "port", label: "Port", placeholder: "587" },
      { key: "username", label: "Username" },
      { key: "password", label: "Password", secret: true },
      { key: "from_address", label: "From address", placeholder: "sales@example.com" },
    ],
  },
  {
    type: "slack",
    label: "Slack",
    description: "Post approved messages to a Slack channel.",
    fields: [
      {
        key: "webhook_url",
        label: "Incoming webhook URL",
        secret: true,
        placeholder: "https://hooks.slack.com/services/…",
      },
    ],
  },
  {
    type: "crm_webhook",
    label: "CRM sync",
    description: "Push lead and deal changes to your CRM as signed events.",
    fields: [
      {
        key: "url",
        label: "Endpoint URL",
        secret: true,
        placeholder: "https://crm.example.com/hooks/cortexa",
      },
    ],
  },
  {
    type: "outbound_webhook",
    label: "Outbound webhook",
    description: "Deliver approved webhook-channel messages to any endpoint.",
    fields: [{ key: "url", label: "Endpoint URL", secret: true }],
  },
  {
    type: "sandbox",
    label: "Sandbox",
    description: "Record approved messages without delivering them — for testing.",
    fields: [],
  },
];

export default function IntegrationsPage() {
  const { activeOrg } = useSession();
  const toast = useToast();
  const orgId = activeOrg?.id ?? null;
  const manager = canManage(activeOrg?.current_user_role);
  const items = useAsync(orgId ? () => integrationApi.list(orgId) : null, [orgId]);

  const [open, setOpen] = useState(false);
  const [type, setType] = useState<IntegrationType>("inbound_webhook");
  const [name, setName] = useState("");
  const [config, setConfig] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<Integration | null>(null);

  if (!orgId) {
    return (
      <div className="page">
        <section className="glass card">
          <EmptyState icon={Plug} title="No workspace selected" />
        </section>
      </div>
    );
  }

  const spec = TYPES.find((t) => t.type === type)!;

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const cleaned = Object.fromEntries(Object.entries(config).filter(([, v]) => v.trim()));
      if (cleaned.port) (cleaned as Record<string, unknown>).port = Number(cleaned.port);
      const created = await integrationApi.create(orgId, {
        name: name.trim() || spec.label,
        type,
        config: cleaned,
      });
      setOpen(false);
      setName("");
      setConfig({});
      setRevealed(created);
      await items.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create integration");
    } finally {
      setBusy(false);
    }
  };

  const toggle = async (i: Integration) => {
    try {
      await integrationApi.update(orgId, i.id, {
        status: i.status === "active" ? "disabled" : "active",
      });
      await items.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not update");
    }
  };

  const rotate = async (i: Integration) => {
    try {
      setRevealed(await integrationApi.rotate(orgId, i.id));
      await items.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not rotate secret");
    }
  };

  const remove = async (i: Integration) => {
    try {
      await integrationApi.remove(orgId, i.id);
      toast.success(`${i.name} removed`);
      await items.reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete");
    }
  };

  const example = revealed?.inbound_url
    ? `BODY='{"email":"jane@acme.com","name":"Jane Doe","body":"Can we get pricing for 20 seats?","external_id":"form-001"}'
TS=$(date +%s)
SIG=$(printf "%s.%s" "$TS" "$BODY" | openssl dgst -sha256 -hmac "${revealed.signing_secret}" | sed 's/^.* //')
curl -X POST "${revealed.inbound_url}" \\
  -H "Content-Type: application/json" \\
  -H "X-Cortexa-Timestamp: $TS" \\
  -H "X-Cortexa-Signature: sha256=$SIG" \\
  -d "$BODY"`
    : null;

  return (
    <div className="page">
      <div className="toolbar">
        <p className="muted">
          Channels the swarm listens to and speaks through. Secrets are never shown again after
          creation.
        </p>
        {manager && (
          <button className="btn btn-primary" onClick={() => setOpen(true)}>
            <Plus size={16} /> Add integration
          </button>
        )}
      </div>

      <ErrorAlert error={items.error} />
      {items.loading && !items.data ? (
        <Skeleton height={200} />
      ) : items.data && items.data.length === 0 ? (
        <section className="glass card">
          <EmptyState icon={Plug} title="No integrations yet">
            Add an inbound webhook to capture leads automatically, and an email, Slack or sandbox
            channel to send approved outreach.
          </EmptyState>
        </section>
      ) : (
        <div className="grid grid-3 stagger">
          {items.data?.map((i) => (
            <section
              key={i.id}
              className="glass glass-interactive card"
              style={{ display: "grid", gap: 12 }}
            >
              <div className="toolbar">
                <div>
                  <div className="card-title">{i.name}</div>
                  <div className="card-subtitle">
                    {TYPES.find((t) => t.type === i.type)?.label ?? humanize(i.type)}
                  </div>
                </div>
                <StatusChip status={i.status} />
              </div>
              {i.inbound_url && (
                <div className="mono" style={{ wordBreak: "break-all" }}>
                  {i.inbound_url}
                </div>
              )}
              {Object.entries(i.config).length > 0 && (
                <div>
                  {Object.entries(i.config).map(([k, v]) => (
                    <div className="kv" key={k}>
                      <span>{humanize(k)}</span>
                      <span>{String(v)}</span>
                    </div>
                  ))}
                </div>
              )}
              <p className="card-subtitle">
                {i.event_count} event{i.event_count === 1 ? "" : "s"}
                {i.last_event_at ? ` · last ${timeAgo(i.last_event_at)}` : ""}
              </p>
              {i.last_error && <ErrorAlert error={i.last_error} />}
              {manager && (
                <div className="toolbar-group">
                  <button className="btn btn-sm" onClick={() => toggle(i)}>
                    <Power size={13} /> {i.status === "active" ? "Disable" : "Enable"}
                  </button>
                  <button className="btn btn-sm" onClick={() => rotate(i)}>
                    <KeyRound size={13} /> Rotate secret
                  </button>
                  <button
                    className="btn btn-sm btn-ghost"
                    onClick={() => remove(i)}
                    aria-label={`Delete ${i.name}`}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              )}
            </section>
          ))}
        </div>
      )}

      <Modal open={open} wide title="Add integration" onClose={() => setOpen(false)}>
        <form className="auth-form" onSubmit={onCreate}>
          <div className="grid grid-3" style={{ gap: 10 }}>
            {TYPES.map((t) => (
              <button
                type="button"
                key={t.type}
                className="deal-card"
                style={{
                  cursor: "pointer",
                  textAlign: "left",
                  color: "inherit",
                  font: "inherit",
                  borderColor: type === t.type ? "rgba(124,92,255,0.8)" : undefined,
                  boxShadow: type === t.type ? "0 0 0 1px rgba(124,92,255,0.6)" : undefined,
                }}
                onClick={() => {
                  setType(t.type);
                  setConfig({});
                }}
                aria-pressed={type === t.type}
              >
                <b style={{ fontSize: 13 }}>{t.label}</b>
                <span className="card-subtitle">{t.description}</span>
              </button>
            ))}
          </div>
          <div className="field">
            <label htmlFor="int-name">Name</label>
            <input
              id="int-name"
              className="input"
              placeholder={spec.label}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          {spec.fields.length > 0 && (
            <div className="form-grid-2">
              {spec.fields.map((f) => (
                <div className="field" key={f.key}>
                  <label htmlFor={`cfg-${f.key}`}>{f.label}</label>
                  <input
                    id={`cfg-${f.key}`}
                    className="input"
                    type={f.secret ? "password" : "text"}
                    placeholder={f.placeholder}
                    value={config[f.key] ?? ""}
                    onChange={(e) => setConfig((c) => ({ ...c, [f.key]: e.target.value }))}
                  />
                </div>
              ))}
            </div>
          )}
          <ErrorAlert error={error} />
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Create integration
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={!!revealed}
        wide
        title="Save your signing secret"
        description="This is the only time it will be shown."
        onClose={() => setRevealed(null)}
      >
        <div className="auth-form">
          <div className="secret-box">{revealed?.signing_secret}</div>
          <p className="card-subtitle">
            Requests are signed with HMAC-SHA256 over{" "}
            <span className="mono">&lt;timestamp&gt;.&lt;body&gt;</span>, and timestamps older than
            five minutes are rejected.
          </p>
          {example && (
            <>
              <div className="nav-label" style={{ padding: 0 }}>
                Send a test message
              </div>
              <pre className="code-block">{example}</pre>
            </>
          )}
          <div className="modal-actions">
            <button className="btn btn-primary" onClick={() => setRevealed(null)}>
              I&apos;ve saved it
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
