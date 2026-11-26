import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type { AgentSlot, CallType, ScheduledCall, ScheduledCallStatus } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { useAsync } from "../../hooks/useAsync";
import { formatClock } from "../../lib/format";
import { addDays, isoDate } from "./SlotCalendar";
import { useLiveRefresh } from "./useLiveRefresh";

const REFRESH_SECONDS = 30;

export const CALL_TYPE_LABELS: Record<CallType, string> = {
  initial_outreach: "Initial Outreach",
  scheduled_callback: "Scheduled Callback",
  rescheduled_call: "Rescheduled Call",
  follow_up_call: "Follow-up Call",
};

export const CALL_STATUS_LABELS: Record<ScheduledCallStatus, string> = {
  scheduled: "Scheduled",
  ready: "Ready",
  in_progress: "In Progress",
  completed: "Completed",
  cancelled: "Cancelled",
  missed: "Missed",
};

/** Badge colours reuse the existing status styles. */
const STATUS_BADGE: Record<ScheduledCallStatus, string> = {
  scheduled: "badge-submitted",
  ready: "badge-approved",
  in_progress: "badge-in_progress",
  completed: "badge-completed",
  cancelled: "badge-cancelled",
  missed: "badge-no_show",
};

/**
 * The voice agent's call schedule for one day, in call slots (one call per slot). Before any
 * call is booked the agent checks this schedule: when it has a call at 9:00, the next patient
 * goes to the next free slot (9:10), and so on. This is not the appointment calendar (when the
 * patient visits the clinic).
 */
export function CallSchedule() {
  const api = useApi();
  const today = isoDate(new Date());
  const [day, setDay] = useState(today);
  const load = useCallback(() => api.getAgentDay(day), [api, day]);
  const { state, reload, refresh } = useAsync(load);
  useLiveRefresh(refresh, REFRESH_SECONDS);

  return (
    <section className="card" aria-label="Agent call schedule">
      <div className="item-header">
        <h2>
          <Icon name="bot" size={18} /> Agent call slots
        </h2>
        <p className="muted" aria-live="polite">
          One call per {state.status === "success" ? state.data.slotMinutes : 10}-minute slot · updates every{" "}
          {REFRESH_SECONDS} seconds{" "}
          <button type="button" className="btn btn-sm" onClick={refresh}>
            Refresh now
          </button>
        </p>
      </div>
      <div className="filter-bar">
        <button type="button" className="btn btn-sm" onClick={() => setDay(addDays(day, -1))}>
          Previous day
        </button>
        <button type="button" className="btn btn-sm" onClick={() => setDay(today)} disabled={day === today}>
          Today
        </button>
        <button type="button" className="btn btn-sm" onClick={() => setDay(addDays(day, 1))}>
          Next day
        </button>
        <FormField label="Date">
          {(props) => <input {...props} type="date" value={day} onChange={(event) => event.target.value && setDay(event.target.value)} />}
        </FormField>
      </div>
      <AsyncView
        state={state}
        onRetry={reload}
        loadingLabel="Loading the agent's call schedule"
        isEmpty={(schedule) => schedule.slots.length === 0}
        emptyTitle="No calling hours"
        emptyMessage="The agent does not call on this day (weekends are off)."
      >
        {(schedule) => <SlotTable slots={schedule.slots} slotMinutes={schedule.slotMinutes} />}
      </AsyncView>
    </section>
  );
}

function SlotTable({ slots, slotMinutes }: { slots: AgentSlot[]; slotMinutes: number }) {
  const [now] = useState(() => Date.now());
  const booked = slots.filter((slot) => !slot.free).length;
  const nextFree = slots.find((slot) => slot.free && new Date(slot.startsAt).getTime() >= now);
  return (
    <>
      <dl className="stat-tiles" aria-label="This day">
        <div>
          <dt>Calls booked</dt>
          <dd>{booked}</dd>
        </div>
        <div>
          <dt>Free slots</dt>
          <dd>{slots.length - booked}</dd>
        </div>
        <div>
          <dt>Next free slot</dt>
          <dd>{nextFree ? formatClock(nextFree.startsAt) : "—"}</dd>
        </div>
      </dl>
      <div className="table-wrap">
        <table>
          <caption className="sr-only">The agent's {slotMinutes}-minute call slots</caption>
          <thead>
            <tr>
              <th scope="col">Time</th>
              <th scope="col">Patient Name</th>
              <th scope="col">MRN</th>
              <th scope="col">Campaign</th>
              <th scope="col">Call Type</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((slot) => {
              const end = new Date(new Date(slot.startsAt).getTime() + slotMinutes * 60_000).toISOString();
              const time = `${formatClock(slot.startsAt)} – ${formatClock(end)}`;
              if (slot.free) {
                return (
                  <tr key={slot.startsAt} className="agent-slot-free">
                    <td className="nowrap">{time}</td>
                    <td colSpan={5} className="muted">
                      Free
                    </td>
                  </tr>
                );
              }
              return slot.calls.map((call, index) => (
                <tr key={`${slot.startsAt}-${call.memberId}-${call.callType}`}>
                  <td className="nowrap">{index === 0 ? time : ""}</td>
                  <CallCells call={call} />
                </tr>
              ));
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}

function CallCells({ call }: { call: ScheduledCall }) {
  return (
    <>
      <td>{call.patientName || "—"}</td>
      <td>
        {call.patientToken ? (
          <Link className="mono" to={`/patients/${call.patientToken}`}>
            {call.patientToken}
          </Link>
        ) : (
          "—"
        )}
      </td>
      <td>{call.campaignName || "—"}</td>
      <td>
        {CALL_TYPE_LABELS[call.callType]}
        {call.reason && <span className="muted"> · {call.reason}</span>}
      </td>
      <td>
        <span className={`badge ${STATUS_BADGE[call.status]}`}>{CALL_STATUS_LABELS[call.status]}</span>
        {call.conversationId && (
          <>
            {" "}
            <Link to={`/conversations/${call.conversationId}`}>View</Link>
          </>
        )}
      </td>
    </>
  );
}
