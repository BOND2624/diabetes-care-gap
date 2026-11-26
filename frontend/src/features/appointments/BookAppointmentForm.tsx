import { useCallback, useState, type FormEvent } from "react";
import { useApi } from "../../api/ApiContext";
import type { Appointment, VisitMode } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import { formatSlot } from "../../lib/format";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";

interface BookAppointmentFormProps {
  memberId: string;
  patientToken: string;
  onBooked: (appointment: Appointment) => void;
  onCancel: () => void;
}

/**
 * A person books a visit for one open care gap. Once a care gap is chosen, only open slots
 * (tomorrow onwards) at a clinic that offers that visit are listed.
 */
export function BookAppointmentForm({ memberId, patientToken, onBooked, onCancel }: BookAppointmentFormProps) {
  const api = useApi();
  const gapLabel = useCareGapLabels();
  const load = useCallback(async () => {
    const gaps = await api.listCareGaps(patientToken);
    return { gaps: gaps.filter((gap) => gap.status === "open") };
  }, [api, patientToken]);
  const { state, reload } = useAsync(load);
  const { pending, error, run } = useAction();
  const [careGapId, setCareGapId] = useState("");
  const chosenGapCode =
    state.status === "success" ? state.data.gaps.find((gap) => gap.id === careGapId)?.code : undefined;
  const loadSlots = useCallback(
    () => (chosenGapCode ? api.listOpenSlots(chosenGapCode) : Promise.resolve(null)),
    [api, chosenGapCode],
  );
  const { state: slotsState, refresh: refreshSlots } = useAsync(loadSlots);
  const slots = slotsState.status === "success" ? (slotsState.data ?? []) : [];
  const [slotId, setSlotId] = useState("");
  const [visitMode, setVisitMode] = useState<VisitMode>("in_person");
  const [errors, setErrors] = useState<{ careGapId?: string; slotId?: string }>({});

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const found = {
      careGapId: careGapId ? undefined : "Choose the care gap this visit closes.",
      slotId: slotId ? undefined : "Choose a time.",
    };
    setErrors(found);
    if (found.careGapId || found.slotId) return;
    const booked = await run(() => api.bookAppointment({ memberId, careGapId, slotId, visitMode }));
    if (booked) {
      onBooked(booked);
      return;
    }
    // Someone (or the voice agent) may have just taken this time: show what is free now.
    setSlotId("");
    refreshSlots();
  }

  return (
    <AsyncView state={state} onRetry={reload} loadingLabel="Loading open slots">
      {({ gaps }) =>
        gaps.length === 0 ? (
          <p className="muted">This patient has no open care gap to book.</p>
        ) : (
          <form className="inline-form" onSubmit={handleSubmit} aria-label={`Book an appointment for ${patientToken}`} noValidate>
            {error && <Banner variant="error">{error}</Banner>}
            <FormField label="Care gap" error={errors.careGapId}>
              {(props) => (
                <select
                  {...props}
                  value={careGapId}
                  onChange={(e) => {
                    setCareGapId(e.target.value);
                    setSlotId(""); // a time at the previous gap's clinic may not fit this one
                  }}
                >
                  <option value="">Choose…</option>
                  {gaps.map((gap) => (
                    <option key={gap.id} value={gap.id}>
                      {gapLabel(gap.code)}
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
                  disabled={!chosenGapCode || slotsState.status === "loading"}
                  onChange={(e) => setSlotId(e.target.value)}
                >
                  <option value="">
                    {!chosenGapCode
                      ? "Choose the care gap first"
                      : slotsState.status === "loading"
                        ? "Loading times…"
                        : slots.length
                          ? "Choose…"
                          : "No open slots for this care gap"}
                  </option>
                  {slots.slice(0, 40).map((slot) => (
                    <option key={slot.id} value={slot.id}>
                      {formatSlot(slot.date, slot.startTime)}
                    </option>
                  ))}
                </select>
              )}
            </FormField>
            <FormField label="Visit type">
              {(props) => (
                <select {...props} value={visitMode} onChange={(e) => setVisitMode(e.target.value as VisitMode)}>
                  <option value="in_person">In person</option>
                  <option value="telehealth">Telehealth</option>
                </select>
              )}
            </FormField>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={pending}>
                {pending ? "Booking…" : "Book appointment"}
              </button>
              <button type="button" className="btn" onClick={onCancel}>
                Cancel
              </button>
            </div>
          </form>
        )
      }
    </AsyncView>
  );
}
