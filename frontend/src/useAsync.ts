import { useCallback, useEffect, useState } from "react";

/** Runs `load` when `deps` change and ignores answers that arrive after a newer request. */
export function useAsync<T>(load: () => Promise<T>, deps: readonly unknown[]) {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    setState((s) => ({ data: s.data, loading: true }));
    load().then(
      (data) => { if (current) setState({ data, loading: false }); },
      (e: unknown) => { if (current) setState({ error: e instanceof Error ? e.message : "Something went wrong", loading: false }); },
    );
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt]);
  return { ...state, retry: useCallback(() => setAttempt((n) => n + 1), []) };
}
