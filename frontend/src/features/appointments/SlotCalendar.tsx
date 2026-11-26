import { useCallback, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type { Slot } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { useAsync } from "../../hooks/useAsync";
import { formatDate } from "../../lib/format";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";
import { useLiveRefresh } from "./useLiveRefresh";

/** How often the calendar asks the server again, so bookings made by the agent show up. */
const REFRESH_SECONDS = 30;

/** What a slot means to someone scheduling right now. */
type SlotState = "free" | "held" | "booked" | "passed";

/** Local calendar date as YYYY-MM-DD (not UTC: the clinic's day). */
export function isoDate(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function addDays(iso: string, days: number): string {
  const date = new Date(`${iso}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** The Monday of the week that contains this day. */
export function mondayOf(iso: string): string {
  const weekday = new Date(`${iso}T00:00:00Z`).getUTCDay(); // 0 = Sunday
  return addDays(iso, -((weekday + 6) % 7));
}

export function dayHeading(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
}

/**
 * A booked visit stays "booked" even once its time has passed (it still says whose it was);
 * an unbooked time that has passed can no longer be offered, so it is "passed".
 */
function slotState(slot: Slot, now: Date): SlotState {
  if (slot.status === "booked") return "booked";
  if (new Date(`${slot.date}T${slot.startTime}:00`) <= now) return "passed";
  return slot.status === "reserved" ? "held" : "free";
}

type View = "day" | "week";

/**
 * The hospital's slots, one day or one week at a time, as they stand right now. One hospital runs
 * every care gap side by side, so each care gap has its own slots on its own timetable: the day
 * view has a column per care gap, the week view a block per care gap in each time. The care-gap
 * dropdown shows one care gap's slots only. Each slot is one block: Free (green), Being booked
 * (amber, held a few minutes while someone confirms), Booked (blue, with the test, the patient's
 * MRN and whether the voice agent or a person booked it) or Passed (grey). It refreshes itself
 * every half minute, so a time the agent just booked turns blue.
 */
export function SlotCalendar({ careGapCode = "" }: { careGapCode?: string }) {
  const api = useApi();
  const today = isoDate(new Date());
  const [view, setView] = useState<View>("day");
  const [selected, setSelected] = useState(today); // the day picked; the week view shows its week
  const weekStart = mondayOf(selected);
  const fromDate = view === "day" ? selected : weekStart;
  const toDate = view === "day" ? selected : addDays(weekStart, 6);
  const load = useCallback(async () => {
    const [slots, open] = await Promise.all([
      api.listSlots({ fromDate, toDate, careGapCode: careGapCode || undefined }),
      // The soonest free slot from tomorrow: offered as a jump when the shown days have none.
      api.listOpenSlots(careGapCode || undefined),
    ]);
    const next = [...open].sort((a, b) => `${a.date}${a.startTime}`.localeCompare(`${b.date}${b.startTime}`))[0];
    return { slots, at: new Date(), nextFree: next ?? null };
  }, [api, fromDate, toDate, careGapCode]);
  const { state, reload, refresh } = useAsync(load);
  const updatedAt = state.status === "success" ? state.data.at : null;
  const step = view === "day" ? 1 : 7;
  const unit = view === "day" ? "day" : "week";

  useLiveRefresh(refresh, REFRESH_SECONDS);

  return (
    <section className="card" aria-label="Slot calendar">
      <div className="item-header">
        <h2>Slot calendar</h2>
        <p className="muted" aria-live="polite">
          Live: updates every {REFRESH_SECONDS} seconds
          {updatedAt && ` · last updated ${updatedAt.toLocaleTimeString("en-US")}`}{" "}
          <button type="button" className="btn btn-sm" onClick={refresh}>
            Refresh now
          </button>
        </p>
      </div>
      <div className="filter-bar">
        <div className="view-switch" role="group" aria-label="Show">
          {(["day", "week"] as const).map((option) => (
            <button
              key={option}
              type="button"
              className={`btn${view === option ? " btn-primary" : ""}`}
              aria-pressed={view === option}
              onClick={() => setView(option)}
            >
              {option === "day" ? "Day" : "Week"}
            </button>
          ))}
        </div>
        <FormField label="Date">
          {(props) => (
            <input
              {...props}
              type="date"
              value={selected}
              onChange={(event) => event.target.value && setSelected(event.target.value)}
            />
          )}
        </FormField>
        <div className="row-actions">
          <button type="button" className="btn" onClick={() => setSelected(addDays(selected, -step))}>
            Previous {unit}
          </button>
          <button type="button" className="btn" onClick={() => setSelected(today)}>
            {view === "day" ? "Today" : "This week"}
          </button>
          <button type="button" className="btn" onClick={() => setSelected(addDays(selected, step))}>
            Next {unit}
          </button>
        </div>
      </div>
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading slots">
        {({ slots, at, nextFree }) => (
          <>
            {nextFree && !slots.some((slot) => slotState(slot, at) === "free") && (
              <p className="slot-next-free" role="note">
                No free slots {view === "day" ? "on this day" : "this week"}. The next free slot is {formatDate(nextFree.date)} at {nextFree.startTime}.{" "}
                {(view === "day" ? nextFree.date !== selected : mondayOf(nextFree.date) !== weekStart) && (
                  <button type="button" className="btn btn-sm" onClick={() => setSelected(nextFree.date)}>
                    Go to that {unit}
                  </button>
                )}
              </p>
            )}
            <WeekGrid
              slots={slots}
              weekStart={weekStart}
              today={today}
              selected={selected}
              onlyDay={view === "day" ? selected : undefined}
              now={at}
              careGapCode={careGapCode}
            />
          </>
        )}
      </AsyncView>
    </section>
  );
}

/** "Tuesday, 17 November 2026". */
function dayLong(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}
function WeekGrid({
  slots,
  weekStart,
  today,
  selected,
  onlyDay,
  now,
  careGapCode,
}: {
  slots: Slot[];
  weekStart: string;
  today: string;
  selected: string;
  /** The day view: the same grid, for this one day. */
  onlyDay?: string;
  now: Date;
  careGapCode: string;
}) {
  const days = useMemo(() => {
    if (onlyDay) return [onlyDay];
    const all = Array.from({ length: 7 }, (_, index) => addDays(weekStart, index));
    // Weekends only when the hospital has slots on them.
    return all.filter((day, index) => index < 5 || slots.some((slot) => slot.date === day));
  }, [slots, weekStart, onlyDay]);
  const times = [...new Set(slots.map((slot) => slot.startTime))].sort();
  const states = new Map(slots.map((slot) => [slot.id, slotState(slot, now)]));
  const count = (wanted: SlotState) => [...states.values()].filter((value) => value === wanted).length;
  const gapLabel = useCareGapLabels();
  // One hospital books every care gap into the same slots: how this week's bookings split up.
  const bookedByGap = new Map<string, number>();
  for (const slot of slots) {
    if (slot.status === "booked" && slot.careGapCode) {
      bookedByGap.set(slot.careGapCode, (bookedByGap.get(slot.careGapCode) ?? 0) + 1);
    }
  }

  return (
    <>
      <p className="muted">
        {onlyDay ? `${dayLong(onlyDay)}${onlyDay === today ? " · today" : ""}` : `${formatDate(weekStart)} – ${formatDate(addDays(weekStart, 6))}`}{" "}
        · one hospital: several care gaps can be booked at the same time
      </p>
      <dl className="stat-tiles" aria-label={onlyDay ? "This day" : "This week"}>
        <div>
          <dt>Free</dt>
          <dd>{count("free")}</dd>
        </div>
        <div>
          <dt>Being booked</dt>
          <dd>{count("held")}</dd>
        </div>
        <div>
          <dt>Booked</dt>
          <dd>{count("booked")}</dd>
        </div>
        <div>
          <dt>Passed</dt>
          <dd>{count("passed")}</dd>
        </div>
      </dl>
      {bookedByGap.size > 0 && (
        <p className="slot-by-gap" aria-label="Booked by care gap">
          <strong>Booked {onlyDay ? "this day" : "this week"} by care gap:</strong>{" "}
          {[...bookedByGap.entries()]
            .sort(([a], [b]) => gapLabel(a).localeCompare(gapLabel(b)))
            .map(([code, booked]) => `${gapLabel(code)} ${booked}`)
            .join(" · ")}
        </p>
      )}
      <ul className="slot-legend" aria-label="Legend">
        <li>
          <span className="slot-block slot-free">Free</span> can be booked
        </li>
        <li>
          <span className="slot-block slot-held">Being booked</span> held for a few minutes
        </li>
        <li>
          <span className="slot-block slot-booked">Booked</span> patient and who booked it
        </li>
        <li>
          <span className="slot-block slot-passed">Passed</span> time has gone
        </li>
      </ul>
      {slots.length === 0 ? (
        <p className="muted">
          No slots {onlyDay ? "on this day" : "this week"}
          {careGapCode ? " for this care gap" : ""}.
        </p>
      ) : (
        <div className="table-scroll">
          <table className="slot-grid">
            <caption className="sr-only">Slots by time and day</caption>
            <thead>
              <tr>
                <th scope="col">Time</th>
                {days.map((day) => (
                  <th
                    key={day}
                    scope="col"
                    className={[day < today ? "slot-day-past" : day === today ? "slot-today" : "", day === selected ? "slot-day-selected" : ""]
                      .filter(Boolean)
                      .join(" ") || undefined}
                  >
                    {dayHeading(day)}
                    {day === today && <span className="muted"> · today</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {times.map((time) => (
                <tr key={time}>
                  <th scope="row">{time}</th>
                  {days.map((day) => {
                    const here = slots.filter((slot) => slot.date === day && slot.startTime === time);
                    return (
                      <td key={day} className="slot-cell">
                        {here.length === 0 ? (
                          <span className="slot-none" aria-label="No slot">
                            —
                          </span>
                        ) : (
                          here.map((slot) => (
                            <SlotBlock key={slot.id} slot={slot} state={states.get(slot.id) ?? "free"} showGap={!careGapCode} />
                          ))
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="slot-free-row">
                <th scope="row">Free slots</th>
                {days.map((day) => (
                  <td key={day}>
                    <strong>
                      {slots.filter((slot) => slot.date === day && states.get(slot.id) === "free").length}
                    </strong>
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </>
  );
}

function SlotBlock({ slot, state, showGap }: { slot: Slot; state: SlotState; showGap: boolean }) {
  const gapLabel = useCareGapLabels();
  if (state === "booked") {
    // Which test was booked, the patient's MRN, and a small agent icon when the agent booked it.
    const byAgent = slot.bookedBy === "voice_agent";
    return (
      <div className="slot-block slot-booked">
        <strong className="slot-test">
          {slot.careGapCode ? gapLabel(slot.careGapCode) : "Booked"}
          {byAgent && (
            <span className="slot-agent" title="Booked by the voice agent during a call">
              <Icon name="bot" size={14} />
              <span className="sr-only">Booked by the voice agent</span>
            </span>
          )}
        </strong>
        {slot.patientToken && (
          <Link className="mono" to={`/patients/${slot.patientToken}`}>
            {slot.patientToken}
          </Link>
        )}
      </div>
    );
  }
  const label = { free: "Free", held: "Being booked", passed: "Passed" }[state];
  // With every care gap shown, each block says whose slot it is (several share one time).
  return (
    <div className={`slot-block slot-${state}`}>
      {label}
      {showGap && slot.serviceLabel && <span className="slot-gap">{slot.serviceLabel}</span>}
    </div>
  );
}
