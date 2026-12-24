import { useCallback, useEffect, useState } from "react";

/** Load on mount and every `ms` (0 = once). `load` must be a stable reference. */
export function usePoll<T>(load: () => Promise<T>, ms = 10000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");

  const refresh = useCallback(
    () =>
      load().then(
        (d) => {
          setData(d);
          setError("");
        },
        (e: unknown) => setError(e instanceof Error ? e.message : "Request failed")
      ),
    [load]
  );

  useEffect(() => {
    refresh();
    if (!ms) return;
    const id = setInterval(refresh, ms);
    return () => clearInterval(id);
  }, [refresh, ms]);

  return { data, error, refresh };
}
