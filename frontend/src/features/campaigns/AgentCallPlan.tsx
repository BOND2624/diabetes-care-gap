import { useCallback, useEffect, useState } from "react";
import { useApi } from "../../api/ApiContext";
import type { AgentDaySchedule, CallPlan, CallPlanDay, CallPlanPreviewInput } from "../../api/types";
import { useAsync } from "../../hooks/useAsync";
import { formatClock, formatDate, formatPercent } from "../../lib/format";

/**
 * The agent call plan for one campaign: how the voice agent's 10-minute call slots are shared
 * with the other running campaigns, day by day (calls made, callbacks, planned first calls and
 * retries, other campaigns, the reserve kept for callbacks and retries, and free slots).
 *
 * Give `campaignId` for a saved campaign (one not running yet is planned as if approved now), or
 * `preview` for the New campaign form (nothing saved). `version` reloads it after a change.
 */
export function AgentCallPlan({
  campaignId,
  preview,
  version = 0,
}: {
  campaignId?: string;
  preview?: CallPlanPreviewInput | null;
  version?: number;
}) {
  const api = useApi();
  const previewKey = preview ? JSON.stringify(preview) : "";
  const debouncedKey = useDebounced(previewKey, 400);
  const load = useCallback(() => {
    void version; // reload after a change on the campaign page
    if (campaignId) return api.getCampaignCallPlan(campaignId);
    if (debouncedKey) return api.previewCampaignCallPlan(JSON.parse(debouncedKey) as CallPlanPreviewInput);
    return Promise.resolve(null);
  }, [api, campaignId, debouncedKey, version]);
  const { state, reload } = useAsync(load);
  const [openDay, setOpenDay] = useState<string | null>(null);

  let body;
  if (!campaignId && !preview) {
    body = <p className="muted">Choose the dates and patients to see when the agent would call them.</p>;
  } else if (state.status === "loading") {
    body = (
      <p className="muted" role="status">
        Planning the agent's calls…
      </p>
    );
  } else if (state.status === "error") {
    body = (
      <p className="field-error">
        Could not load the call plan.{" "}
        <button type="button" className="btn btn-sm" onClick={reload}>
          Try again
        </button>
      </p>
    );
  } else if (!state.data) {
    body = <p className="muted">Choose the dates and patients to see when the agent would call them.</p>;
  } else {
    body = (
      <PlanBody
        plan={state.data}
        campaignId={campaignId}
        openDay={openDay}
        onOpenDay={(day) => setOpenDay(day === openDay ? null : day)}
      />
    );
  }
  return (
    <section className="card call-plan" aria-label="Agent call plan" aria-live="polite">
      <h2>Agent call plan</h2>
      <p className="card-subtitle">
        The voice agent makes one call per 10-minute slot and shares its day with the other running campaigns.
        {campaignId ? " The plan follows every change: new campaigns, patients added or paused, callbacks, retries." : ""}
      </p>
      {body}
    </section>
  );
}

function PlanBody({
  plan,
  campaignId,
  openDay,
  onOpenDay,
}: {
  plan: CallPlan;
  campaignId?: string;
  openDay: string | null;
  onOpenDay: (day: string) => void;
}) {
  const days = plan.days.filter((day) => day.slots > 0);
  const peak = Math.max(1, ...days.map((day) => day.slots - day.past));
  const others = plan.sharingWith.filter((other) => other.planned > 0);
  if (plan.patientsToCall === 0 && plan.planned === 0) {
    return (
      <p className="muted">
        No calls to plan: every patient has been called or has a callback booked, or the campaign's dates have passed.
      </p>
    );
  }
  return (
    <>
      <dl className="plan-summary">
        <div>
          <dt>Patients to call</dt>
          <dd>{plan.patientsToCall}</dd>
        </div>
        <div>
          <dt>Planned</dt>
          <dd>
            {plan.planned}
            {plan.retries > 0 && <span className="muted"> ({plan.retries} retries)</span>}
          </dd>
        </div>
        <div>
          <dt>Calls per day</dt>
          <dd>{plan.callsPerDay ? `~${plan.callsPerDay}` : "—"}</dd>
        </div>
        <div>
          <dt>Calling days</dt>
          <dd>
            {plan.firstCallDay && plan.lastCallDay
              ? plan.firstCallDay === plan.lastCallDay
                ? formatDate(plan.firstCallDay)
                : `${shortDay(plan.firstCallDay)} – ${shortDay(plan.lastCallDay)}`
              : "—"}
          </dd>
        </div>
        <div>
          <dt>Share of the agent</dt>
          <dd>{formatPercent(plan.shareOfAgent)}</dd>
        </div>
      </dl>

      {plan.wontFit > 0 && (
        <p className="slot-short" role="alert">
          <strong>{plan.wontFit}</strong> {plan.wontFit === 1 ? "patient does" : "patients do"} not fit in the agent's
          free call slots before the end date. Choose later dates or a wider calling window, or ask an Admin to raise
          the agent's calls per hour.
        </p>
      )}
      {plan.later > 0 && (
        <p className="muted">
          {plan.later} more {plan.later === 1 ? "call is" : "calls are"} planned as the days come (the plan looks six
          weeks ahead).
        </p>
      )}
      <p className="plan-sharing">
        {others.length === 0
          ? "No other campaign is calling in these days: this campaign gets every free slot except the reserve."
          : `Shares the agent with ${others.map((o) => `${o.campaignName} (${o.planned} calls)`).join(", ")}. Each day is split by how many patients each campaign still has per day left.`}
      </p>

      <div className="plan-days" role="list" aria-label="Calls per day">
        {days.map((day) => (
          <DayColumn
            key={day.day}
            day={day}
            peak={peak}
            open={openDay === day.day}
            onOpen={campaignId ? () => onOpenDay(day.day) : undefined}
          />
        ))}
      </div>
      <ul className="plan-legend" aria-label="Legend">
        <li><span className="swatch seg-made" /> Calls made</li>
        <li><span className="swatch seg-callback" /> Callbacks</li>
        <li><span className="swatch seg-first" /> First calls planned</li>
        <li><span className="swatch seg-retry" /> Retries planned</li>
        <li><span className="swatch seg-others" /> Other campaigns</li>
        <li><span className="swatch seg-reserve" /> Kept for callbacks and retries</li>
        <li><span className="swatch seg-free" /> Free</li>
      </ul>

      {openDay && campaignId && <DaySlots campaignId={campaignId} day={openDay} />}

      {plan.upcoming.length > 0 && (
        <div className="plan-upcoming">
          <h3>Next calls</h3>
          <ul>
            {plan.upcoming.map((call) => (
              <li key={`${call.startsAt}-${call.patientToken ?? ""}`}>
                <span className="plan-when">
                  {shortDay(localDay(call.startsAt))}{" "}
                  {formatClock(call.startsAt)}
                </span>
                <span>{call.patientToken ?? "New patient"}</span>
                <span className={`plan-kind plan-kind-${call.kind}`}>{call.kind === "retry" ? "Retry" : "First call"}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

function DayColumn({
  day,
  peak,
  open,
  onOpen,
}: {
  day: CallPlanDay;
  peak: number;
  open: boolean;
  onOpen?: () => void;
}) {
  const left = Math.max(0, day.slots - day.past);
  const mine = day.made + day.callbacks + day.firstCalls + day.retries;
  const reserve = Math.min(day.reserve, day.free);
  const segments: [string, number][] = [
    ["seg-made", day.made],
    ["seg-callback", day.callbacks],
    ["seg-first", day.firstCalls],
    ["seg-retry", day.retries],
    ["seg-others", day.others],
    ["seg-reserve", reserve],
    ["seg-free", Math.max(0, day.free - reserve)],
  ];
  const label =
    `${formatDate(day.day)}: ${mine} of this campaign's calls` +
    (day.firstCalls ? `, ${day.firstCalls} first calls planned` : "") +
    (day.retries ? `, ${day.retries} retries planned` : "") +
    (day.callbacks ? `, ${day.callbacks} callbacks` : "") +
    (day.made ? `, ${day.made} made` : "") +
    `, ${day.others} for other campaigns, ${day.free} free of ${left} slots`;
  const bar = (
    <>
      <span className="plan-count">{mine || ""}</span>
      <span className="plan-bar" style={{ height: `${Math.max(12, (left / peak) * 100)}%` }} aria-hidden="true">
        {segments.map(([kind, count]) =>
          count > 0 ? <span key={kind} className={`seg ${kind}`} style={{ flexGrow: count }} /> : null,
        )}
      </span>
      <span className="plan-day-label">
        <span>{weekday(day.day)}</span>
        <span>{dayOfMonth(day.day)}</span>
      </span>
    </>
  );
  const className = `plan-day${day.inCampaign ? "" : " plan-day-outside"}${open ? " plan-day-open" : ""}`;
  return (
    <div role="listitem" className="plan-day-item">
      {onOpen ? (
        <button type="button" className={className} aria-label={label} aria-expanded={open} onClick={onOpen}>
          {bar}
        </button>
      ) : (
        <div className={className} aria-label={label} title={label}>
          {bar}
        </div>
      )}
    </div>
  );
}

/** One day's slots for this campaign (the same rows as the Agent Call Schedule). */
function DaySlots({ campaignId, day }: { campaignId: string; day: string }) {
  const api = useApi();
  const load = useCallback(() => api.getAgentDay(day, campaignId), [api, day, campaignId]);
  const { state } = useAsync<AgentDaySchedule>(load);
  if (state.status === "loading") return <p className="muted" role="status">Loading {formatDate(day)}…</p>;
  if (state.status === "error") return <p className="field-error">Could not load {formatDate(day)}.</p>;
  const calls = state.data.slots.flatMap((slot) => slot.calls);
  return (
    <div className="plan-day-slots" aria-label={`Calls on ${formatDate(day)}`}>
      <h3>{formatDate(day)}</h3>
      {calls.length === 0 ? (
        <p className="muted">No calls for this campaign on this day.</p>
      ) : (
        <ul>
          {calls.map((call) => (
            <li key={`${call.scheduledAt}-${call.memberId}`}>
              <span className="plan-when">{formatClock(call.scheduledAt)}</span>
              <span>{call.patientToken}</span>
              <span className="muted">{callLabel(call.callType)}</span>
              <span className="muted">{callStatus(call.status)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function callLabel(type: string): string {
  return (
    {
      initial_outreach: "First call",
      follow_up_call: "Retry",
      scheduled_callback: "Callback",
      rescheduled_call: "Moved callback",
    }[type] ?? type
  );
}

function callStatus(status: string): string {
  return status.charAt(0).toUpperCase() + status.slice(1).replaceAll("_", " ");
}

function useDebounced<T>(value: T, ms: number): T {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return current;
}

const weekday = (day: string) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" });
const dayOfMonth = (day: string) => String(Number(day.slice(8, 10)));
const shortDay = (day: string) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
const localDay = (iso: string) => {
  const date = new Date(iso);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
};
