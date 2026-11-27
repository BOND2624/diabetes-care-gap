import { useEffect, useRef, useState, type FormEvent } from "react";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { humanize } from "../../lib/format";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";
import { useBrowserCall, type CallPhase, type Caption } from "./useBrowserCall";

/** The care items the voice agent can call about. */
const CARE_ITEMS = ["A1c", "Eye", "KED", "PCP"] as const;

const PHASE_LABEL: Record<CallPhase, string> = {
  idle: "Ready",
  connecting: "Connecting…",
  live: "On the call",
  ending: "Ending…",
  ended: "Call ended",
  error: "Not connected",
};

const SPEAKER_LABEL: Record<Caption["speaker"], string> = {
  agent: "Agent",
  patient: "You (as the agent heard it)",
  system: "System",
};

function clock(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  return `${Math.floor(safe / 60)}:${String(safe % 60).padStart(2, "0")}`;
}

function useElapsed(since: number | null, running: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return undefined;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [running]);
  return since ? (now - since) / 1000 : 0;
}

/**
 * Talk to the voice agent out loud, as a test patient, from the browser: the agent hears the
 * microphone, answers in its own voice, and the captions show exactly what it heard. Standalone
 * for now: nothing is saved to campaigns, conversations or the Worklist.
 */
export function BrowserCallPage() {
  const call = useBrowserCall();
  const careGapLabel = useCareGapLabels();
  const [firstName, setFirstName] = useState("Alex");
  const [birthDate, setBirthDate] = useState("1960-05-17");
  const [careItem, setCareItem] = useState<string>("Eye");
  const captionsEnd = useRef<HTMLLIElement | null>(null);
  const onCall = call.phase === "connecting" || call.phase === "live" || call.phase === "ending";
  const elapsed = useElapsed(call.startedAt, call.phase === "live");
  const mockMode = import.meta.env.VITE_USE_MOCK_API === "true";
  const supported = typeof window !== "undefined" && "AudioWorkletNode" in window && !!navigator.mediaDevices;

  useEffect(() => {
    captionsEnd.current?.scrollIntoView?.({ block: "nearest" });
  }, [call.captions.length]);

  function onStart(event: FormEvent) {
    event.preventDefault();
    void call.start({ first_name: firstName.trim(), date_of_birth: birthDate, care_gap_code: careItem });
  }

  return (
    <>
      <PageHeader
        title="Browser call"
        description="Talk to the voice agent out loud, as a test patient. Nothing is saved to campaigns, conversations or the Worklist."
      />
      {mockMode && (
        <Banner variant="info">Browser calls need the backend: they don't run with the offline demo data.</Banner>
      )}
      {!supported && (
        <Banner variant="warning">
          This browser can't make calls. Use a recent Chrome or Edge, on localhost or an https address.
        </Banner>
      )}
      {call.error && <Banner variant="error">{call.error}</Banner>}

      <div className="call-layout">
        <section className="card call-panel" aria-label="Call">
          <form onSubmit={onStart} aria-label="Test patient">
            <h2>Test patient</h2>
            <p className="muted">The agent checks this first name and date of birth before it says why it is calling.</p>
            <FormField label="First name">
              {(props) => (
                <input {...props} value={firstName} disabled={onCall} onChange={(e) => setFirstName(e.target.value)} />
              )}
            </FormField>
            <FormField label="Date of birth">
              {(props) => (
                <input
                  {...props}
                  type="date"
                  value={birthDate}
                  disabled={onCall}
                  onChange={(e) => setBirthDate(e.target.value)}
                />
              )}
            </FormField>
            <FormField label="Care item">
              {(props) => (
                <select {...props} value={careItem} disabled={onCall} onChange={(e) => setCareItem(e.target.value)}>
                  {CARE_ITEMS.map((code) => (
                    <option key={code} value={code}>
                      {careGapLabel(code)}
                    </option>
                  ))}
                </select>
              )}
            </FormField>
            {!onCall && (
              <button
                type="submit"
                className="btn btn-primary"
                disabled={mockMode || !supported || !firstName.trim() || !birthDate}
              >
                <Icon name="phone" size={15} />
                {call.phase === "ended" || call.phase === "error" ? "Call again" : "Start call"}
              </button>
            )}
          </form>

          <div className="call-status" aria-live="polite">
            <span className={`call-dot call-dot-${call.phase}`} aria-hidden="true" />
            <strong>{PHASE_LABEL[call.phase]}</strong>
            {call.phase === "live" && (
              <span className="muted">
                {call.agentSpeaking ? "Agent speaking" : call.muted ? "Muted" : "Listening"} · {clock(elapsed)} of{" "}
                {clock(call.maxSeconds)}
              </span>
            )}
          </div>

          {call.phase === "live" && (
            <>
              <div className="call-meter" aria-hidden="true">
                <span style={{ width: `${Math.round(call.micLevel * 100)}%` }} />
              </div>
              <div className="form-actions">
                <button type="button" className="btn" onClick={call.toggleMute} aria-pressed={call.muted}>
                  {call.muted ? "Unmute" : "Mute"}
                </button>
                <button type="button" className="btn btn-danger" onClick={call.hangUp}>
                  Hang up
                </button>
              </div>
            </>
          )}
          <p className="hint">Use headphones if you can, so the agent doesn't hear itself. Speak normally; you can interrupt it.</p>
        </section>

        <section className="card call-captions" aria-label="Live captions">
          <h2>What was said</h2>
          {call.captions.length === 0 ? (
            <p className="muted">Captions appear here: the agent's words, and yours as the agent heard them.</p>
          ) : (
            <ol className="call-caption-list" aria-live="polite">
              {call.captions.map((caption, index) => (
                <li key={index} className={`call-caption call-caption-${caption.speaker}`}>
                  <span className="call-caption-speaker">{SPEAKER_LABEL[caption.speaker]}</span>
                  <span>{caption.text}</span>
                </li>
              ))}
              <li ref={captionsEnd} aria-hidden="true" />
            </ol>
          )}
        </section>
      </div>

      {call.summary && (
        <section className="card" aria-label="Call result">
          <h2>How the call ended</h2>
          <dl className="call-summary">
            <dt>Outcome</dt>
            <dd>
              {humanize(call.summary.outcome)}
              {call.transferred ? " (handed to a person)" : ""}
            </dd>
            <dt>Identity</dt>
            <dd>{call.summary.verified ? "Verified" : "Not verified"}</dd>
            {call.summary.appointment && (
              <>
                <dt>Booked</dt>
                <dd>{call.summary.appointment}</dd>
              </>
            )}
            {call.summary.callback && (
              <>
                <dt>Callback</dt>
                <dd>{call.summary.callback}</dd>
              </>
            )}
            {call.summary.escalations.length > 0 && (
              <>
                <dt>Handed to the care team</dt>
                <dd>{call.summary.escalations.map(humanize).join(", ")}</dd>
              </>
            )}
            {call.summary.barriers.length > 0 && (
              <>
                <dt>Barriers</dt>
                <dd>{call.summary.barriers.map(humanize).join(", ")}</dd>
              </>
            )}
            {call.summary.safety_interventions.length > 0 && (
              <>
                <dt>Code stepped in</dt>
                <dd>{call.summary.safety_interventions.map(humanize).join(", ")}</dd>
              </>
            )}
          </dl>
          <p className="muted">{call.summary.summary}</p>
        </section>
      )}
    </>
  );
}
