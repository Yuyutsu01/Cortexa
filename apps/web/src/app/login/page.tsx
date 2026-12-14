"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Bot, Lock, Mail, ShieldCheck, Sparkles, User, Workflow } from "lucide-react";
import { useSession } from "@/lib/session";
import { useSystemHealth } from "@/lib/hooks";
import { BrandMark } from "@/components/layout/AppShell";
import { ErrorAlert } from "@/components/ui/primitives";

type Mode = "login" | "register";

const FEATURES = [
  {
    icon: Bot,
    title: "Agent swarm",
    text: "Specialized AI agents for every stage",
    g: "linear-gradient(135deg,#7c5cff,#4f46e5)",
  },
  {
    icon: Workflow,
    title: "Automated follow-ups",
    text: "Context-aware sequences",
    g: "linear-gradient(135deg,#22d3ee,#0284c7)",
  },
  {
    icon: ShieldCheck,
    title: "Tenant isolation",
    text: "RBAC & immutable audit trail",
    g: "linear-gradient(135deg,#f472b6,#be185d)",
  },
  {
    icon: Sparkles,
    title: "Revenue intelligence",
    text: "Signals from every conversation",
    g: "linear-gradient(135deg,#fbbf24,#ea580c)",
  },
];

export default function LoginPage() {
  const { status, login, register } = useSession();
  const router = useRouter();
  const { health } = useSystemHealth(20000);
  const healthLoading = !health;

  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (status === "authenticated") router.replace("/dashboard");
  }, [status, router]);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, password, fullName);
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  };

  const apiUp = health?.status === "ok";

  return (
    <div className="auth">
      <section className="auth-intro stagger">
        <BrandMark />
        <h1>
          Close more deals with an <span className="gradient-text">AI-native</span> sales engine.
        </h1>
        <p>
          Cortexa orchestrates a swarm of specialized agents that capture, enrich, qualify and
          follow up — while your team focuses on the conversations that matter.
        </p>
        <div className="feature-list">
          {FEATURES.map((f) => (
            <div key={f.title} className="glass glass-interactive feature">
              <span className="stat-icon" style={{ ["--tile-gradient" as string]: f.g }}>
                <f.icon size={16} />
              </span>
              <div>
                <b>{f.title}</b>
                <span>{f.text}</span>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="glass auth-card">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 10,
          }}
        >
          <h2>{mode === "login" ? "Welcome back" : "Create your account"}</h2>
          <span className="api-pill" title="Backend API status">
            <span
              className={`dot ${healthLoading ? "dot-warning" : apiUp ? "dot-good" : "dot-critical"}`}
            />
            {healthLoading ? "Checking API" : apiUp ? "API online" : "API offline"}
          </span>
        </div>
        <p className="card-subtitle" style={{ marginTop: 4 }}>
          {mode === "login"
            ? "Sign in to your Cortexa workspace."
            : "Start automating your pipeline in under a minute."}
        </p>

        <div className="auth-tabs" role="tablist">
          <div className="pill" data-pos={mode === "login" ? 0 : 1} />
          <button
            role="tab"
            aria-selected={mode === "login"}
            onClick={() => setMode("login")}
            type="button"
          >
            Sign in
          </button>
          <button
            role="tab"
            aria-selected={mode === "register"}
            onClick={() => setMode("register")}
            type="button"
          >
            Register
          </button>
        </div>

        <form className="auth-form" onSubmit={onSubmit}>
          {mode === "register" && (
            <div className="field">
              <label htmlFor="fullName">Full name</label>
              <div className="input-wrap">
                <User size={16} />
                <input
                  id="fullName"
                  className="input"
                  placeholder="Ada Lovelace"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  autoComplete="name"
                />
              </div>
            </div>
          )}
          <div className="field">
            <label htmlFor="email">Email</label>
            <div className="input-wrap">
              <Mail size={16} />
              <input
                id="email"
                className="input"
                type="email"
                placeholder="you@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                required
              />
            </div>
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <div className="input-wrap">
              <Lock size={16} />
              <input
                id="password"
                className="input"
                type="password"
                placeholder={mode === "register" ? "At least 8 characters" : "••••••••"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={mode === "register" ? 8 : undefined}
                required
              />
            </div>
          </div>

          <ErrorAlert error={error} />

          <button
            className="btn btn-primary btn-block"
            type="submit"
            disabled={busy}
            style={{ height: 46 }}
          >
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
            <ArrowRight size={16} />
          </button>
        </form>
      </section>
    </div>
  );
}
