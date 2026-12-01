import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type { ChatThreadRow } from "../../api/types";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { useAsync } from "../../hooks/useAsync";
import { formatDate, humanize } from "../../lib/format";
import { useBrowserCall, type CallPhase, type Caption } from "./useBrowserCall";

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
 * The voice agent calls a patient of a running campaign, out loud, through the browser: you play
 * the patient into the microphone, the agent answers in its own voice, and the captions show what
 * it heard. The call is a real conversation, saved like a chat: identity checked against the
 * patient's file, real appointment slots, outcomes, Worklist items and callbacks.
 */
export function BrowserCallPage() {
  const api = useApi();
  const call = useBrowserCall();
  const [campaignId, setCampaignId] = useState("");
  const [memberId, setMemberId] = useState("");
  const loadCampaigns = useCallback(
    async () => (await api.listCampaigns()).filter((campaign) => campaign.status === "running"),
    [api],
  );
  const campaigns = useAsync(loadCampaigns).state;
  const loadPatients = useCallback(
    () => (campaignId ? api.listChatThreads(campaignId) : Promise.resolve([] as ChatThreadRow[])),
    [api, campaignId],
  );
  const patients = useAsync(loadPatients);
  const rows = patients.state.status === "success" ? patients.state.data : [];
  const chosen = rows.find((row) => row.memberId === memberId) ?? null;
  // The chosen patient's details, for reference while playing them (the agent asks the date of birth).
  const loadDetails = useCallback(
    () => (memberId ? api.getChatThread(memberId) : Promise.resolve(null)),
    [api, memberId],
  );
  const details = useAsync(loadDetails).state;
  const captionsEnd = useRef<HTMLLIElement | null>(null);
  const onCall = call.phase === "connecting" || call.phase === "live" || call.phase === "ending";
  const elapsed = useElapsed(call.startedAt, call.phase === "live");
  const mockMode = import.meta.env.VITE_USE_MOCK_API === "true";
  const supported = typeof window !== "undefined" && "AudioWorkletNode" in window && !!navigator.mediaDevices;

  useEffect(() => {
    captionsEnd.current?.scrollIntoView?.({ block: "nearest" });
  }, [call.captions.length]);

  // After a call the patient's status has changed (booked, callback, closed): refresh the list.
  const { refresh } = patients;
  useEffect(() => {
    if (call.phase === "ended") refresh();
  }, [call.phase, refresh]);

  function onStart(event: FormEvent) {
    event.preventDefault();
    if (chosen) void call.start({ campaign_member_id: chosen.memberId });
  }

  return (
    <>
      <PageHeader
        title="Browser call"
        description="The voice agent calls a campaign patient out loud; you answer as the patient. The call is saved like a chat."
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
          <form onSubmit={onStart} aria-label="Patient to call">
            <h2>Patient to call</h2>
            <p className="muted">
              The agent checks the patient's date of birth (from their record) before it says why it is calling.
            </p>
            <FormField label="Campaign">
              {(props) => (
                <select
                  {...props}
                  value={campaignId}
                  disabled={onCall || campaigns.status !== "success"}
                  onChange={(e) => {
                    setCampaignId(e.target.value);
                    setMemberId("");
                  }}
                >
                  <option value="">
                    {campaigns.status === "loading" ? "Loading campaigns…" : "Choose a running campaign"}
                  </option>
                  {campaigns.status === "success" &&
                    campaigns.data.map((campaign) => (
                      <option key={campaign.id} value={campaign.id}>
                        {campaign.name}
                      </option>
                    ))}
                </select>
              )}
            </FormField>
            <FormField label="Patient">
              {(props) => (
                <select
                  {...props}
                  value={memberId}
                  disabled={onCall || !campaignId || patients.state.status !== "success"}
                  onChange={(e) => setMemberId(e.target.value)}
                >
                  <option value="">{campaignId ? "Choose a patient" : "Choose the campaign first"}</option>
                  {rows.map((row) => (
                    <option key={row.memberId} value={row.memberId} disabled={!row.canChat}>
                      {row.patientName} ({row.patientToken}){row.canChat ? "" : " · can't be called now"}
                    </option>
                  ))}
                </select>
              )}
            </FormField>
            {chosen && !chosen.canChat && chosen.whyNot && <p className="field-error">{chosen.whyNot}</p>}
            {chosen && details.status === "success" && details.data && (
              <dl className="call-patient" aria-label="Patient details">
                <div>
                  <dt>Name</dt>
                  <dd>{details.data.patient.fullName}</dd>
                </div>
                <div>
                  <dt>MRN</dt>
                  <dd>{chosen.patientToken}</dd>
                </div>
                <div>
                  <dt>Date of birth</dt>
                  <dd>{formatDate(details.data.patient.dateOfBirth)}</dd>
                </div>
                <div>
                  <dt>ZIP code</dt>
                  <dd>{details.data.patient.zipCode}</dd>
                </div>
              </dl>
            )}
            {campaigns.status === "success" && campaigns.data.length === 0 && (
              <p className="muted">No campaign is running. Start one on the Campaigns page.</p>
            )}
            {!onCall && (
              <button
                type="submit"
                className="btn btn-primary"
                disabled={mockMode || !supported || !chosen || !chosen.canChat}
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
              {humanize(call.summary.outcome_status ?? call.summary.outcome)}
              {call.transferred ? " (handed to a person)" : ""}
            </dd>
            <dt>Next step</dt>
            <dd>{humanize(call.summary.next_action)}</dd>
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
          {call.summary.summary && <p className="muted">{call.summary.summary}</p>}
          <p className="card-links">
            <Link to={`/conversations/${call.summary.conversation_id}`}>Open the saved conversation</Link>
          </p>
        </section>
      )}
    </>
  );
}
