"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { parseApiDate } from "@/lib/format";

export interface ActivityPoint {
  /** Local-midnight date for the bucket. */
  date: Date;
  count: number;
}

interface ActivityChartProps {
  points: ActivityPoint[];
  height?: number;
  label?: string;
}

const PAD = { top: 16, right: 12, bottom: 26, left: 32 };

function niceMax(v: number): number {
  if (v <= 4) return 4;
  const pow = 10 ** Math.floor(Math.log10(v));
  const step = [1, 2, 2.5, 5, 10].find((s) => s * pow * 4 >= v) ?? 10;
  return step * pow * 4;
}

/** Monotone-ish smoothing via Catmull-Rom → cubic Bézier (clamped to the plot). */
function smoothPath(xy: [number, number][], minY: number, maxY: number): string {
  if (xy.length === 0) return "";
  if (xy.length === 1) return `M ${xy[0][0]} ${xy[0][1]}`;
  let d = `M ${xy[0][0]} ${xy[0][1]}`;
  for (let i = 0; i < xy.length - 1; i++) {
    const p0 = xy[i - 1] ?? xy[i];
    const p1 = xy[i];
    const p2 = xy[i + 1];
    const p3 = xy[i + 2] ?? p2;
    const t = 0.18;
    const clampY = (y: number) => Math.min(maxY, Math.max(minY, y));
    const c1: [number, number] = [p1[0] + (p2[0] - p0[0]) * t, clampY(p1[1] + (p2[1] - p0[1]) * t)];
    const c2: [number, number] = [p2[0] - (p3[0] - p1[0]) * t, clampY(p2[1] - (p3[1] - p1[1]) * t)];
    d += ` C ${c1[0]} ${c1[1]}, ${c2[0]} ${c2[1]}, ${p2[0]} ${p2[1]}`;
  }
  return d;
}

const dayFmt = (d: Date) => d.toLocaleDateString(undefined, { month: "short", day: "numeric" });

/**
 * Single-series area chart of daily activity with a crosshair + tooltip.
 * One series → no legend; the card title names it.
 */
export function ActivityChart({ points, height = 220, label = "events" }: ActivityChartProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [VIEW_W, setViewW] = useState(640);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      const w = Math.round(entry.contentRect.width);
      if (w > 0) setViewW(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const geo = useMemo(() => {
    const max = niceMax(Math.max(0, ...points.map((p) => p.count)));
    const plotW = VIEW_W - PAD.left - PAD.right;
    const plotH = height - PAD.top - PAD.bottom;
    const step = points.length > 1 ? plotW / (points.length - 1) : 0;
    const x = (i: number) => PAD.left + i * step;
    const y = (v: number) => PAD.top + plotH - (v / max) * plotH;
    const xy = points.map((p, i) => [x(i), y(p.count)] as [number, number]);
    const baseline = PAD.top + plotH;
    const line = smoothPath(xy, PAD.top, baseline);
    const area = xy.length
      ? `${line} L ${xy[xy.length - 1][0]} ${baseline} L ${xy[0][0]} ${baseline} Z`
      : "";
    const ticks = [0, max / 4, max / 2, (3 * max) / 4, max];
    return { max, plotW, plotH, step, x, y, xy, line, area, ticks, baseline };
  }, [points, height, VIEW_W]);

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const svg = e.currentTarget.ownerSVGElement;
    if (!svg || points.length === 0) return;
    const rect = svg.getBoundingClientRect();
    const vx = ((e.clientX - rect.left) / rect.width) * VIEW_W;
    const i = geo.step ? Math.round((vx - PAD.left) / geo.step) : 0;
    setHover(Math.max(0, Math.min(points.length - 1, i)));
  };

  const total = points.reduce((s, p) => s + p.count, 0);
  const labelEvery = Math.max(1, Math.ceil(points.length / Math.max(2, Math.floor(VIEW_W / 80))));
  const hp = hover !== null ? points[hover] : null;
  const hxy = hover !== null ? geo.xy[hover] : null;

  return (
    <div className="chart" ref={wrapRef}>
      <svg
        viewBox={`0 0 ${VIEW_W} ${height}`}
        style={{ height }}
        role="img"
        aria-label={`Daily ${label} over the last ${points.length} days, ${total} total`}
      >
        <defs>
          <linearGradient id="line-gradient" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#7c5cff" />
            <stop offset="100%" stopColor="#22d3ee" />
          </linearGradient>
          <linearGradient id="area-gradient" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#338ced" stopOpacity="0.38" />
            <stop offset="100%" stopColor="#338ced" stopOpacity="0" />
          </linearGradient>
        </defs>

        <g className="chart-grid">
          {geo.ticks.map((t) => (
            <line key={t} x1={PAD.left} x2={VIEW_W - PAD.right} y1={geo.y(t)} y2={geo.y(t)} />
          ))}
        </g>

        <g className="chart-axis">
          {geo.ticks.map((t) => (
            <text key={t} x={PAD.left - 8} y={geo.y(t) + 4} textAnchor="end">
              {Number.isInteger(t) ? t : t.toFixed(1)}
            </text>
          ))}
          {points.map((p, i) =>
            i % labelEvery === 0 || i === points.length - 1 ? (
              <text key={i} x={geo.x(i)} y={height - 6} textAnchor="middle">
                {dayFmt(p.date)}
              </text>
            ) : null
          )}
        </g>

        <path className="chart-area" d={geo.area} fill="url(#area-gradient)" />
        <path className="chart-line" d={geo.line} vectorEffect="non-scaling-stroke" />

        {hxy && (
          <g pointerEvents="none">
            <line
              x1={hxy[0]}
              x2={hxy[0]}
              y1={PAD.top}
              y2={geo.baseline}
              stroke="rgba(255,255,255,0.25)"
              strokeDasharray="3 4"
              vectorEffect="non-scaling-stroke"
            />
          </g>
        )}

        <rect
          x={PAD.left - 10}
          y={0}
          width={geo.plotW + 20}
          height={height}
          fill="transparent"
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        />
      </svg>

      {hxy && (
        <span
          aria-hidden="true"
          style={{
            position: "absolute",
            left: `${(hxy[0] / VIEW_W) * 100}%`,
            top: hxy[1],
            width: 10,
            height: 10,
            marginLeft: -5,
            marginTop: -5,
            borderRadius: "50%",
            background: "#22d3ee",
            boxShadow: "0 0 0 2px #0e1322, 0 0 14px #22d3ee",
            pointerEvents: "none",
          }}
        />
      )}

      {hp && hxy && (
        <div
          className="chart-tooltip"
          style={{ left: `${(hxy[0] / VIEW_W) * 100}%`, top: hxy[1] - 8 }}
        >
          <strong>
            {hp.count} {hp.count === 1 ? label.replace(/s$/, "") : label}
          </strong>
          <span>
            {hp.date.toLocaleDateString(undefined, {
              weekday: "short",
              month: "short",
              day: "numeric",
            })}
          </span>
        </div>
      )}
    </div>
  );
}

/** Bucket ISO timestamps into the last `days` local calendar days. */
export function bucketByDay(timestamps: string[], days = 14): ActivityPoint[] {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const buckets: ActivityPoint[] = Array.from({ length: days }, (_, i) => {
    const d = new Date(today);
    d.setDate(today.getDate() - (days - 1 - i));
    return { date: d, count: 0 };
  });
  for (const ts of timestamps) {
    const d = parseApiDate(ts);
    d.setHours(0, 0, 0, 0);
    const idx = Math.round((d.getTime() - buckets[0].date.getTime()) / 86_400_000);
    if (idx >= 0 && idx < days) buckets[idx].count += 1;
  }
  return buckets;
}
