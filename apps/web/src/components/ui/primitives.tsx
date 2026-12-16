"use client";

import { useEffect, type ReactNode } from "react";
import { AlertCircle, type LucideIcon } from "lucide-react";
import { hueFor, initials } from "@/lib/format";

export function Avatar({
  name,
  email,
  size = "md",
}: {
  name?: string | null;
  email?: string;
  size?: "sm" | "md";
}) {
  const key = email || name || "?";
  return (
    <span
      className={`avatar${size === "sm" ? " avatar-sm" : ""}`}
      style={{ ["--hue" as string]: hueFor(key) }}
      aria-hidden="true"
    >
      {initials(name, email)}
    </span>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
}: {
  icon: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-orb">
        <Icon size={26} />
      </div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function ErrorAlert({ error }: { error: Error | string | null | undefined }) {
  if (!error) return null;
  return (
    <div className="alert alert-error" role="alert">
      <AlertCircle size={16} />
      <span>{typeof error === "string" ? error : error.message}</span>
    </div>
  );
}

export function Skeleton({
  height = 16,
  width = "100%",
}: {
  height?: number;
  width?: number | string;
}) {
  return <div className="skeleton" style={{ height, width }} />;
}

export function StatTile({
  icon: Icon,
  label,
  value,
  foot,
  gradient,
  glow,
  loading,
}: {
  icon: LucideIcon;
  label: string;
  value: ReactNode;
  foot?: ReactNode;
  gradient: string;
  glow: string;
  loading?: boolean;
}) {
  return (
    <div
      className="glass glass-interactive stat"
      style={{ ["--tile-gradient" as string]: gradient, ["--tile-glow" as string]: glow }}
    >
      <div className="stat-ripple" />
      <div className="stat-top">
        <span className="stat-label">{label}</span>
        <span className="stat-icon">
          <Icon size={19} />
        </span>
      </div>
      <div className="stat-value">{loading ? <Skeleton height={30} width={70} /> : value}</div>
      {foot && <div className="stat-foot">{foot}</div>}
    </div>
  );
}

export function Modal({
  open,
  title,
  description,
  onClose,
  children,
  wide = false,
}: {
  open: boolean;
  title: string;
  description?: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <div
        className={`glass modal${wide ? " modal-wide" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <h3>{title}</h3>
        {description && <p className="card-subtitle">{description}</p>}
        <div style={{ marginTop: 18 }}>{children}</div>
      </div>
    </div>
  );
}
