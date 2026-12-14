"use client";

import { useEffect } from "react";

const SELECTOR = ".glass-interactive, .btn";

/**
 * One delegated pointer listener that feeds `--mx` / `--my` to the hovered
 * glass card or button, powering the CSS liquid sheen and fill effects.
 */
export function LiquidPointer() {
  useEffect(() => {
    let frame = 0;
    let last: PointerEvent | null = null;

    const apply = () => {
      frame = 0;
      if (!last) return;
      const target = (last.target as Element | null)?.closest?.(SELECTOR) as HTMLElement | null;
      if (!target) return;
      const rect = target.getBoundingClientRect();
      target.style.setProperty("--mx", `${last.clientX - rect.left}px`);
      target.style.setProperty("--my", `${last.clientY - rect.top}px`);
    };

    const onMove = (e: PointerEvent) => {
      last = e;
      if (!frame) frame = requestAnimationFrame(apply);
    };

    window.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("pointerover", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerover", onMove);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  return null;
}
