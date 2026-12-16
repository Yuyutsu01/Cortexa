import { useId } from "react";
import { AlertTriangle, CheckCircle2, Loader2, XCircle } from "lucide-react";

interface LiquidGaugeProps {
  /** 0–100 fill level. */
  value: number;
  size?: number;
  caption?: string;
  loading?: boolean;
  /** "health" (default): 100% = healthy. "score": a 0-100 rating such as a lead score. */
  mode?: "health" | "score";
}

function scoreTone(value: number) {
  if (value >= 70) return { a: "#22d3ee", b: "#7c5cff", label: "Hot", Icon: CheckCircle2 };
  if (value >= 55) return { a: "#38bdf8", b: "#6366f1", label: "Sales-ready", Icon: CheckCircle2 };
  if (value >= 30) return { a: "#fbb315", b: "#f18a59", label: "Nurture", Icon: AlertTriangle };
  return { a: "#f87171", b: "#dc3c3d", label: "Cold", Icon: XCircle };
}

function toneFor(value: number) {
  if (value >= 100) return { a: "#22d3ee", b: "#7c5cff", label: "Healthy", Icon: CheckCircle2 };
  if (value > 0) return { a: "#fbb315", b: "#f18a59", label: "Degraded", Icon: AlertTriangle };
  return { a: "#f87171", b: "#dc3c3d", label: "Offline", Icon: XCircle };
}

/** Two sine waves, two periods wide, so a -50% translate loops seamlessly. */
function wavePath(width: number, amplitude: number, phase: number): string {
  const period = width / 2;
  let d = `M 0 ${amplitude}`;
  for (let x = 0; x <= width * 2; x += 4) {
    const y = amplitude + Math.sin((x / period) * Math.PI * 2 + phase) * amplitude;
    d += ` L ${x} ${y.toFixed(2)}`;
  }
  d += ` L ${width * 2} ${width * 2} L 0 ${width * 2} Z`;
  return d;
}

/**
 * Circular "liquid fill" gauge: animated waves inside a glass sphere, with the
 * fill height encoding the value. State is always spelled out with icon + label.
 */
export function LiquidGauge({
  value,
  size = 180,
  caption,
  loading,
  mode = "health",
}: LiquidGaugeProps) {
  const id = useId().replace(/:/g, "");
  const clamped = Math.max(0, Math.min(100, value));
  const tone = mode === "score" ? scoreTone(clamped) : toneFor(clamped);
  const r = size / 2;
  const inner = r - 8;
  // Keep a sliver of liquid visible at 0 so the sphere never reads as empty glass.
  const level = size - 8 - (Math.max(clamped, 6) / 100) * (size - 16);

  return (
    <div className="gauge" style={{ width: size, height: size }}>
      <div className="gauge-halo" />
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        role="img"
        aria-label={
          loading
            ? `${caption ?? "Health"}: checking`
            : `${caption ?? "Health"}: ${clamped}% — ${tone.label}`
        }
      >
        <defs>
          <clipPath id={`clip-${id}`}>
            <circle cx={r} cy={r} r={inner} />
          </clipPath>
          <linearGradient id={`liquid-${id}`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={tone.a} />
            <stop offset="100%" stopColor={tone.b} />
          </linearGradient>
          <radialGradient id={`glass-${id}`} cx="35%" cy="25%" r="80%">
            <stop offset="0%" stopColor="rgba(255,255,255,0.28)" />
            <stop offset="45%" stopColor="rgba(255,255,255,0.04)" />
            <stop offset="100%" stopColor="rgba(255,255,255,0.0)" />
          </radialGradient>
        </defs>

        <circle cx={r} cy={r} r={inner} fill="rgba(4,6,13,0.55)" />

        <g clipPath={`url(#clip-${id})`}>
          <g
            className="gauge-level"
            style={{ transform: `translateY(${loading ? size : level}px)` }}
          >
            <g transform="translate(0,-10)">
              <path
                className="gauge-wave back"
                d={wavePath(size, 7, Math.PI)}
                fill={`url(#liquid-${id})`}
              />
            </g>
            <g transform="translate(0,-8)">
              <path
                className="gauge-wave front"
                d={wavePath(size, 6, 0)}
                fill={`url(#liquid-${id})`}
              />
            </g>
          </g>
        </g>

        <circle cx={r} cy={r} r={inner} fill={`url(#glass-${id})`} />
        <circle
          cx={r}
          cy={r}
          r={inner}
          fill="none"
          stroke="rgba(255,255,255,0.22)"
          strokeWidth="1.5"
        />
        <circle
          cx={r}
          cy={r}
          r={r - 1}
          fill="none"
          stroke="rgba(255,255,255,0.08)"
          strokeWidth="1"
        />
        <ellipse
          cx={r * 0.72}
          cy={r * 0.5}
          rx={r * 0.22}
          ry={r * 0.09}
          fill="rgba(255,255,255,0.35)"
          transform={`rotate(-35 ${r * 0.72} ${r * 0.5})`}
        />
      </svg>
      <div className="gauge-label">
        <div className="gauge-value">
          {loading ? "—" : mode === "score" ? clamped : `${clamped}%`}
        </div>
        <div className="gauge-caption">
          {loading ? (
            <Loader2 size={12} className="spin" aria-hidden="true" />
          ) : (
            <tone.Icon size={12} aria-hidden="true" />
          )}
          {loading ? "Checking" : tone.label}
        </div>
      </div>
    </div>
  );
}
