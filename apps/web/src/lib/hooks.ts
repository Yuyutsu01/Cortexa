"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { fetchHealth, fetchReadiness, type HealthResponse, type ReadinessResponse } from "./api";

interface AsyncState<T> {
  data: T | null;
  error: Error | null;
  loading: boolean;
  reload: () => Promise<void>;
}

/**
 * Run an async loader whenever its dependencies change. Stale responses from
 * superseded calls are discarded so fast org switching never shows mixed data.
 */
export function useAsync<T>(loader: (() => Promise<T>) | null, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState<boolean>(loader !== null);
  const callId = useRef(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  const run = useCallback(async () => {
    const fn = loaderRef.current;
    const id = ++callId.current;
    if (!fn) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await fn();
      if (id === callId.current) setData(result);
    } catch (e) {
      if (id === callId.current) setError(e instanceof Error ? e : new Error(String(e)));
    } finally {
      if (id === callId.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    setData(null);
    void run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload: run };
}

export interface SystemHealth {
  health: HealthResponse | null;
  readiness: ReadinessResponse | null;
  loading: boolean;
  lastChecked: Date | null;
  refresh: () => Promise<void>;
  /** 0–100: share of API, database and Redis that are up. */
  score: number;
  /** True until both probes have reported at least once. */
  pending: boolean;
}

/** Poll liveness + readiness probes on an interval. */
export function useSystemHealth(intervalMs = 15000): SystemHealth {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [lastChecked, setLastChecked] = useState<Date | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    // Publish each probe as soon as it lands: readiness can take seconds when a
    // dependency is timing out, and liveness shouldn't wait on it.
    await Promise.all([fetchHealth().then(setHealth), fetchReadiness().then(setReadiness)]);
    setLastChecked(new Date());
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
    const t = setInterval(refresh, intervalMs);
    return () => clearInterval(t);
  }, [refresh, intervalMs]);

  const up = [
    health?.status === "ok",
    readiness?.components?.database?.status === "healthy",
    readiness?.components?.redis?.status === "healthy",
  ].filter(Boolean).length;

  return {
    health,
    readiness,
    loading,
    lastChecked,
    refresh,
    score: Math.round((up / 3) * 100),
    pending: !health || !readiness,
  };
}

/** Call ``callback`` every ``ms`` while ``enabled`` (e.g. poll while agent tasks are active). */
export function useInterval(callback: () => void, ms: number, enabled = true): void {
  const saved = useRef(callback);
  saved.current = callback;
  useEffect(() => {
    if (!enabled) return;
    const id = setInterval(() => saved.current(), ms);
    return () => clearInterval(id);
  }, [ms, enabled]);
}
