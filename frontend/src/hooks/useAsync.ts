import { useCallback, useEffect, useRef, useState } from "react";

export type AsyncState<T> =
  | { status: "loading" }
  | { status: "error"; error: unknown }
  | { status: "success"; data: T };

/**
 * Runs `load` and tracks loading / error / success.
 * Pass a function wrapped in useCallback: when it changes (for example new filters), it runs again.
 * - reload(): runs again and shows the loading state (used by "Try again").
 * - refresh(): runs again but keeps the current data on screen (used after an action).
 */
export function useAsync<T>(load: () => Promise<T>) {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading" });
  const [runCount, setRunCount] = useState(0);
  const keepDataRef = useRef(false);

  useEffect(() => {
    let ignore = false; // Drops a slow answer that arrives after a newer request started.
    if (!keepDataRef.current) setState({ status: "loading" });
    keepDataRef.current = false;

    load().then(
      (data) => {
        if (!ignore) setState({ status: "success", data });
      },
      (error: unknown) => {
        if (!ignore) setState({ status: "error", error });
      },
    );
    return () => {
      ignore = true;
    };
  }, [load, runCount]);

  const reload = useCallback(() => setRunCount((count) => count + 1), []);
  const refresh = useCallback(() => {
    keepDataRef.current = true;
    setRunCount((count) => count + 1);
  }, []);

  return { state, reload, refresh };
}
