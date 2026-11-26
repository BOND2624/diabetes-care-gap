import { useEffect } from "react";

/**
 * Keeps a live view in step with the server: asks again every `seconds`, and at once when the
 * person comes back to the tab or window (a booking made elsewhere shows without waiting).
 */
export function useLiveRefresh(refresh: () => void, seconds: number) {
  useEffect(() => {
    const timer = window.setInterval(refresh, seconds * 1000);
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refresh, seconds]);
}
