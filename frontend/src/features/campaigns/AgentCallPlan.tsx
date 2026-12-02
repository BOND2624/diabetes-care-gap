import { useCallback, useEffect, useState } from "react";
import { useApi } from "../../api/ApiContext";
import type {
  AgentDaySchedule,
  CallPlan,
  CallPlanDay,
  CallPlanPreviewInput,
  SlotState,
} from "../../api/types";
import { useAsync } from "../../hooks/useAsync";
import { formatClock, formatDate, formatPercent } from "../../lib/format";

const SLOT_MS = 10 * 60_000;

/** How each slot reads, in the legend and in each cell's tooltip. */
const STATE_LABEL: Record<SlotState, string> = {
  made: "Called",
  callback: "Callback booked",
  first: "First call planned",
  retry: "Retry planned",
  other: "Another campaign",
  free: "Free",
  missed: "Passed, no call",
};
const LEGEND: SlotState[] = ["made", "callback", "first", "retry", "other", "free", "missed"];

/**
 * The agent call plan for one campaign: the voice agent's day, one cell per 10-minute call slot,
 * one row per day. Past days and the part of today already gone show what happened (calls made,
 * and the time that passed with no call); the rest shows the plan (callbacks booked, first calls
 * and retries planned, other campaigns' calls, and free slots).
 *
 * Give `campaignId` for a saved campaign (one not running yet is planned as if approved now), or
 * `preview` for the New campaign form (nothing saved). `version` reloads it after a change.
 */
export function AgentCallPlan({
  campaignId,
  preview,
  version = 0,
  note,
}: {
  campaignId?: string;
  preview?: CallPlanPreviewInput | null;
  version?: number;
  /** A line above the plan, e.g. that only the patients the free slots allow are planned. */
  note?: string;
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
        The voice agent makes one call per 10-minute slot and shares its day with the other running campaigns. Each
        row is a day, each cell a slot.
      </p>
      {note && <p className="plan-note">{note}</p>}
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
  const others = plan.sharingWith.filter((other) => other.planned > 0);
  if (plan.patientsToCall === 0 && plan.planned === 0 && !days.some((day) => day.made > 0)) {
    return (
      <p className="muted">
        No calls to plan: every patient has been called or has a callback booked, or the campaign's dates have passed.
      </p>
    );
  }
  const scale = days.find((day) => day.firstSlot) ?? null;
  return (
    <>
      <dl className="plan-summary">
        <div>
          <dt>Patients still to call</dt>
          <dd>{plan.patientsToCall}</dd>
        </div>
        <div>
          <dt>Calls planned</dt>
          <dd>
            {plan.planned}
            {plan.retries > 0 && <span className="muted"> ({plan.retries} retries)</span>}
          </dd>
        </div>
        <div>
          <dt>Calling days</dt>
          <dd>
            {plan.firstCallDay && plan.lastCallDay
              ? plan.firstCallDay === plan.lastCallDay
                ? shortDay(plan.firstCallDay)
                : `${shortDay(plan.firstCallDay)} – ${shortDay(plan.lastCallDay)}`
              : "—"}
          </dd>
        </div>
        <div>
          <dt>Calls per day</dt>
          <dd>{plan.callsPerDay ? `~${plan.callsPerDay}` : "—"}</dd>
        </div>
        <div>
          <dt>Agent time it gets</dt>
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
          ? "No other campaign is calling in these days, so this campaign gets every free slot."
          : `Shared with ${others.map((o) => `${o.campaignName} (${o.planned} calls)`).join(", ")}: each day is split by how many patients each campaign still has per day left.`}{" "}
        About a fifth of each day is kept free for callbacks and retries.
      </p>

      <ul className="plan-legend" aria-label="Legend">
        {LEGEND.map((state) => (
          <li key={state}>
            <span className={`swatch cell-${state}`} /> {STATE_LABEL[state]}
          </li>
        ))}
      </ul>

      <div className="plan-timeline">
        {scale && <HourScale day={scale} />}
        <ul className="plan-rows" aria-label="The agent's days, slot by slot">
          {days.map((day) => (
            <DayRow
              key={day.day}
              day={day}
              open={openDay === day.day}
              onOpen={campaignId ? () => onOpenDay(day.day) : undefined}
            />
          ))}
        </ul>
      </div>

      {openDay && campaignId && <DaySlots campaignId={campaignId} day={openDay} />}

      {plan.upcoming.length > 0 && (
        <div className="plan-upcoming">
          <h3>Next calls</h3>
          <ul>
            {plan.upcoming.map((call) => (
              <li key={`${call.startsAt}-${call.patientToken ?? ""}`}>
                <span className="plan-when">
                  {shortDay(localDay(call.startsAt))} {formatClock(call.startsAt)}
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

/** The hours along the top of the timeline (every day has the same calling window). */
function HourScale({ day }: { day: CallPlanDay }) {
  const start = new Date(day.firstSlot!).getTime();
  const ticks: { label: string; left: number }[] = [];
  for (let i = 0; i < day.slots; i += 1) {
    const at = new Date(start + i * SLOT_MS);
    if (at.getMinutes() === 0) ticks.push({ label: hourLabel(at), left: (i / day.slots) * 100 });
  }
  return (
    <div className="plan-hours" aria-hidden="true">
      <span className="plan-row-label" />
      <span className="plan-hour-track">
        {ticks.map((tick) => (
          <span key={tick.label} style={{ left: `${tick.left}%` }}>
            {tick.label}
          </span>
        ))}
      </span>
      <span className="plan-row-count" />
    </div>
  );
}

function DayRow({ day, open, onOpen }: { day: CallPlanDay; open: boolean; onOpen?: () => void }) {
  const start = day.firstSlot ? new Date(day.firstSlot).getTime() : 0;
  const isToday = day.day === localDay(new Date().toISOString());
  const mine = day.made + day.callbacks + day.firstCalls + day.retries;
  const summary = [
    day.made && `${day.made} called`,
    day.callbacks && `${day.callbacks} callbacks`,
    day.firstCalls && `${day.firstCalls} first calls planned`,
    day.retries && `${day.retries} retries planned`,
    day.others && `${day.others} for other campaigns`,
    day.free && `${day.free} free`,
    day.missed && `${day.missed} passed with no call`,
  ]
    .filter(Boolean)
    .join(", ");
  const label = (
    <>
      <span>{shortDay(day.day)}</span>
      {day.isPast && <small>past</small>}
      {isToday && <small>today</small>}
    </>
  );
  const className = `plan-row${day.isPast ? " plan-row-past" : ""}${day.inCampaign ? "" : " plan-row-outside"}${
    open ? " plan-row-open" : ""
  }`;
  return (
    <li className={className} aria-label={`${formatDate(day.day)}: ${summary || "no slots"}`}>
      {onOpen ? (
        <button type="button" className="plan-row-label" aria-expanded={open} onClick={onOpen}>
          {label}
        </button>
      ) : (
        <span className="plan-row-label">{label}</span>
      )}
      <span className="plan-cells" aria-hidden="true">
        {day.states.map((state, index) => (
          <span
            key={index}
            className={`cell cell-${state}`}
            title={`${formatClock(new Date(start + index * SLOT_MS).toISOString())} · ${STATE_LABEL[state]}`}
          />
        ))}
      </span>
      <span className="plan-row-count">{mine ? `${mine} ${mine === 1 ? "call" : "calls"}` : ""}</span>
    </li>
  );
}

/** One day's calls for this campaign (the same rows as the Agent Call Schedule). */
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

const hourLabel = (at: Date) => {
  const hour = at.getHours();
  return `${hour % 12 === 0 ? 12 : hour % 12}${hour < 12 ? "a" : "p"}`;
};
const shortDay = (day: string) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
const localDay = (iso: string) => {
  const date = new Date(iso);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
};
