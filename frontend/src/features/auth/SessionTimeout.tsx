import { useEffect, useRef, useState } from "react";
import { useApi } from "../../api/ApiContext";
import { setAuthToken } from "../../api/http";
import { useAuth } from "./AuthContext";

/** Sign out after this long without a click, key press, touch or scroll. */
export const IDLE_LIMIT_MS = 30 * 60_000;
/** Warn this long before signing out. */
export const WARNING_MS = 2 * 60_000;
/**
 * While the person is active, swap the token for a fresh one this often. The backend token lasts
 * 60 minutes, so an active session never reaches it (at most 30 idle + 10 minutes old).
 */
export const RENEW_EVERY_MS = 10 * 60_000;
const CHECK_EVERY_MS = 1_000;
const ACTIVITY_EVENTS = ["mousedown", "keydown", "touchstart", "wheel"] as const;

/**
 * Keeps a working session signed in and signs out an unattended one: the token is renewed while
 * the person is active, a warning appears after 28 minutes without activity, and at 30 minutes
 * the session ends (patient data must not stay open on an unattended computer). The clock is the
 * real time, so a computer that slept through the 30 minutes signs out on waking.
 */
export function SessionTimeout() {
  const api = useApi();
  const { signOutIdle } = useAuth();
  // Set when the signed-in page mounts (signing in is activity, and a fresh token was just issued).
  const lastActivity = useRef(0);
  const lastRenewal = useRef(0);
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);

  useEffect(() => {
    lastActivity.current = Date.now();
    lastRenewal.current = Date.now();
    const markActive = () => {
      lastActivity.current = Date.now();
    };
    for (const name of ACTIVITY_EVENTS) window.addEventListener(name, markActive, { passive: true });
    return () => {
      for (const name of ACTIVITY_EVENTS) window.removeEventListener(name, markActive);
    };
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => {
      const now = Date.now();
      const idle = now - lastActivity.current;
      if (idle >= IDLE_LIMIT_MS) {
        signOutIdle();
        return;
      }
      if (idle >= IDLE_LIMIT_MS - WARNING_MS) {
        setSecondsLeft(Math.ceil((IDLE_LIMIT_MS - idle) / 1000));
        return;
      }
      setSecondsLeft(null);
      const activeSinceRenewal = lastActivity.current > lastRenewal.current;
      if (activeSinceRenewal && now - lastRenewal.current >= RENEW_EVERY_MS) {
        lastRenewal.current = now;
        // A refused renewal (account disabled meanwhile) reaches the usual "session expired" path.
        api.refreshSession().then(setAuthToken, () => undefined);
      }
    }, CHECK_EVERY_MS);
    return () => window.clearInterval(timer);
  }, [api, signOutIdle]);

  if (secondsLeft === null) return null;
  const minutes = Math.floor(secondsLeft / 60);
  const seconds = String(secondsLeft % 60).padStart(2, "0");
  return (
    <div className="session-warning-backdrop">
      <div className="card session-warning" role="alertdialog" aria-labelledby="session-warning-title" aria-describedby="session-warning-text">
        <h2 id="session-warning-title">Are you still there?</h2>
        <p id="session-warning-text">
          You will be signed out in{" "}
          <strong>
            {minutes}:{seconds}
          </strong>{" "}
          because there has been no activity for a while. This keeps patient details safe on an unattended computer.
        </p>
        <div className="form-actions">
          <button
            type="button"
            className="btn btn-primary"
            // eslint-disable-next-line jsx-a11y/no-autofocus -- the one action that matters right now
            autoFocus
            onClick={() => {
              lastActivity.current = Date.now();
              lastRenewal.current = Date.now();
              setSecondsLeft(null);
              api.refreshSession().then(setAuthToken, () => undefined);
            }}
          >
            Stay signed in
          </button>
          <button type="button" className="btn" onClick={signOutIdle}>
            Sign out now
          </button>
        </div>
      </div>
    </div>
  );
}
