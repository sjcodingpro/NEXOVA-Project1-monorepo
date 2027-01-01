"use client";

import { useCallback, useEffect, useRef, useState } from "react";

const INTERVAL_MS = 3000;

/**
 * Loads data, then loads it again every 3 seconds while `keepPolling(data)` is true. A failed
 * refresh keeps the last data on screen and tries again. `load` and `keepPolling` must be stable
 * (module-level functions or useCallback).
 */
export function usePolling<T>(load: () => Promise<T>, keepPolling: (data: T) => boolean) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const latestRequest = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++latestRequest.current;
    try {
      const next = await load();
      if (request !== latestRequest.current) return; // a newer request is already on its way
      setData(next);
      setError(null);
    } catch (err) {
      if (request !== latestRequest.current) return;
      setError(err instanceof Error ? err.message : "Could not load the data.");
    }
  }, [load]);

  /** Changes the loaded data without a request. Does nothing before the first load. */
  const update = useCallback((change: (current: T) => T) => {
    setData((current) => (current === null ? null : change(current)));
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh();
  }, [refresh]);

  const active = data !== null && keepPolling(data);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void refresh(), INTERVAL_MS);
    return () => clearInterval(timer);
  }, [active, refresh]);

  return { data, error, refresh, update };
}
