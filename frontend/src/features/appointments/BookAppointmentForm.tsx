import { useCallback, useMemo, useState, type FormEvent } from "react";
import { useApi } from "../../api/ApiContext";
import type { Appointment, Slot } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import { formatSlotStart } from "../../lib/format";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";

interface BookAppointmentFormProps {
  memberId: string;
  patientToken: string;
  /** The care gap the patient's campaign closes: the visit is booked for it, never asked. */
  careGapCode: string | null;
  onBooked: (appointment: Appointment) => void;
  onCancel: () => void;
}

/** "2026-11-30" as "Mon, Nov 30, 2026". */
function dayLabel(isoDate: string): string {
  return new Date(`${isoDate}T00:00:00Z`).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

function timeLabel(slot: Slot): string {
  return formatSlotStart(`${slot.date}T${slot.startTime}`).time;
}

/**
 * Book Appointment: a date, then a time on that date. Only days with a free slot (tomorrow
 * onwards) at a clinic that offers the campaign's visit are listed, and only that day's free times.
 */
export function BookAppointmentForm({ memberId, patientToken, careGapCode, onBooked, onCancel }: BookAppointmentFormProps) {
  const api = useApi();
  const gapLabel = useCareGapLabels();
  const load = useCallback(async () => {
    if (!careGapCode) return { gapId: null, slots: [] as Slot[] };
    const [gaps, slots] = await Promise.all([api.listCareGaps(patientToken), api.listOpenSlots(careGapCode)]);
    const gap = gaps.find((row) => row.code === careGapCode && row.status === "open");
    return { gapId: gap?.id ?? null, slots };
  }, [api, patientToken, careGapCode]);
  const { state, reload, refresh } = useAsync(load);
  const { pending, error, run } = useAction();
  const [date, setDate] = useState("");
  const [slotId, setSlotId] = useState("");
  const [errors, setErrors] = useState<{ date?: string; slotId?: string }>({});

  // Free slots grouped by day, earliest first.
  const byDay = useMemo(() => {
    const days = new Map<string, Slot[]>();
    const slots = state.status === "success" ? state.data.slots : [];
    for (const slot of [...slots].sort((a, b) => `${a.date}${a.startTime}`.localeCompare(`${b.date}${b.startTime}`))) {
      days.set(slot.date, [...(days.get(slot.date) ?? []), slot]);
    }
    return days;
  }, [state]);
  const times = byDay.get(date) ?? [];

  async function handleSubmit(event: FormEvent, gapId: string) {
    event.preventDefault();
    const found = {
      date: date ? undefined : "Choose a date.",
      slotId: slotId ? undefined : "Choose a time.",
    };
    setErrors(found);
    if (found.date || found.slotId) return;
    const booked = await run(() => api.bookAppointment({ memberId, careGapId: gapId, slotId }));
    if (booked) {
      onBooked(booked);
      return;
    }
    // Someone (or the voice agent) may have just taken this time: show what is free now.
    setSlotId("");
    refresh();
  }

  const cancel = (
    <button type="button" className="btn" onClick={onCancel}>
      Cancel
    </button>
  );

  return (
    <section className="book-appointment" aria-label={`Book an appointment for ${patientToken}`}>
      <h3>Book Appointment</h3>
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading free dates">
        {({ gapId }) =>
          !careGapCode || !gapId ? (
            <>
              <p className="muted">This patient has no open care gap for this campaign to book.</p>
              <div className="form-actions">{cancel}</div>
            </>
          ) : (
            <form className="book-form" onSubmit={(event) => void handleSubmit(event, gapId)} noValidate>
              <p className="muted book-for">
                For <strong>{gapLabel(careGapCode)}</strong>, the campaign's care gap.
              </p>
              {error && <Banner variant="error">{error}</Banner>}
              {byDay.size === 0 ? (
                <p className="muted">No free appointment slots for this care gap. An Admin can add slots.</p>
              ) : (
                <div className="book-fields">
                  <FormField label="Date" error={errors.date}>
                    {(props) => (
                      <select
                        {...props}
                        value={date}
                        onChange={(event) => {
                          setDate(event.target.value);
                          setSlotId(""); // the times belong to the day
                        }}
                      >
                        <option value="">Choose a date…</option>
                        {[...byDay.keys()].map((day) => (
                          <option key={day} value={day}>
                            {dayLabel(day)}
                          </option>
                        ))}
                      </select>
                    )}
                  </FormField>
                  <FormField label="Time" error={errors.slotId}>
                    {(props) => (
                      <select
                        {...props}
                        value={slotId}
                        disabled={!date}
                        onChange={(event) => setSlotId(event.target.value)}
                      >
                        <option value="">{date ? "Choose a time…" : "Choose the date first"}</option>
                        {times.map((slot) => (
                          <option key={slot.id} value={slot.id}>
                            {timeLabel(slot)}
                          </option>
                        ))}
                      </select>
                    )}
                  </FormField>
                </div>
              )}
              <div className="form-actions">
                {byDay.size > 0 && (
                  <button type="submit" className="btn btn-primary" disabled={pending}>
                    {pending ? "Booking…" : "Book appointment"}
                  </button>
                )}
                {cancel}
              </div>
            </form>
          )
        }
      </AsyncView>
    </section>
  );
}
