import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import { APPOINTMENT_STATUSES, type Appointment, type AppointmentStatus } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { StatusBadge } from "../../components/StatusBadge";
import { Tabs } from "../../components/Tabs";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import { formatClock, formatDayLong, humanize } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";
import { CallSchedule } from "./CallSchedule";
import { SlotCalendar } from "./SlotCalendar";

/**
 * What a person can record about a visit that is still pending or booked. Attended and No-show
 * only once the visit time has come; Cancel at any time (after a confirmation).
 */
const OUTCOMES: { status: AppointmentStatus; label: string }[] = [
  { status: "completed", label: "Attended" },
  { status: "no_show", label: "No-show" },
];

export function AppointmentsPage() {
  const [view, setView] = useState("visits");
  // One hospital books several kinds of visit: the care gap, not a clinic, narrows what is shown.
  const [careGapCode, setCareGapCode] = useState("");
  return (
    <>
      <PageHeader
        title="Appointments"
        description="Visits booked by the agent or by staff, every slot's live availability for each care gap, and the schedule of the agent's outreach calls."
      />
      <CareGapFilter value={careGapCode} onChange={setCareGapCode} />
      <Tabs
        label="Appointments view"
        activeId={view}
        onChange={setView}
        tabs={[
          { id: "visits", label: "Booked visits" },
          { id: "calendar", label: "Slot calendar" },
          { id: "calls", label: "Agent Call Schedule" },
        ]}
      >
        {view === "visits" ? (
          <VisitList careGapCode={careGapCode} />
        ) : view === "calendar" ? (
          <SlotCalendar careGapCode={careGapCode} />
        ) : (
          <CallSchedule />
        )}
      </Tabs>
    </>
  );
}

/** The care gap whose appointments and slots are shown. A filter only: it never changes a visit. */
function CareGapFilter({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  const api = useApi();
  const load = useCallback(() => api.getCampaignOptions(), [api]);
  const { state } = useAsync(load);
  return (
    <div className="card filter-bar">
      <FormField label="Care Gap" hint="Shows only this care gap's visits and the slots that can take it.">
        {(props) => (
          <select {...props} value={value} onChange={(event) => onChange(event.target.value)}>
            <option value="">All care gaps</option>
            {state.status === "success" &&
              state.data.careGapTypes.map((type) => (
                <option key={type.code} value={type.code}>
                  {type.label}
                </option>
              ))}
          </select>
        )}
      </FormField>
    </div>
  );
}

function VisitList({ careGapCode }: { careGapCode: string }) {
  const api = useApi();
  const [status, setStatus] = useState<AppointmentStatus | "">("booked");
  const load = useCallback(
    () => api.listAppointments({ status: status || undefined, careGapCode: careGapCode || undefined }),
    [api, status, careGapCode],
  );
  const { state, reload, refresh } = useAsync(load);
  const [notice, setNotice] = useState<string | null>(null);

  return (
    <>
      {notice && <Banner variant="success">{notice}</Banner>}
      <div className="card filter-bar">
        <FormField label="Status">
          {(props) => (
            <select {...props} value={status} onChange={(e) => setStatus(e.target.value as AppointmentStatus | "")}>
              <option value="">All</option>
              {APPOINTMENT_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
            </select>
          )}
        </FormField>
      </div>
      <AsyncView
        state={state}
        onRetry={reload}
        loadingLabel="Loading appointments"
        isEmpty={(rows) => rows.length === 0}
        emptyTitle="No appointments"
        emptyMessage={careGapCode ? "No appointments for this care gap with this status." : "No appointments with this status."}
      >
        {(rows) => (
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Appointments</caption>
              <thead>
                <tr>
                  <th scope="col">Patient Name</th>
                  <th scope="col">MRN</th>
                  <th scope="col">Care Gap</th>
                  <th scope="col">Appointment Date</th>
                  <th scope="col">Appointment Time</th>
                  <th scope="col">Visit Mode</th>
                  <th scope="col">Status</th>
                  <th scope="col">Confirmation ID</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <AppointmentRow
                    key={row.id}
                    appointment={row}
                    onChanged={(message) => {
                      setNotice(message);
                      refresh();
                    }}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </AsyncView>
    </>
  );
}

function AppointmentRow({ appointment, onChanged }: { appointment: Appointment; onChanged: (message: string) => void }) {
  const api = useApi();
  const user = useCurrentUser();
  const gapLabel = useCareGapLabels();
  const { pending, error, run } = useAction();
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const active = appointment.status === "booked" || appointment.status === "pending";
  const visitTimeCome = new Date(appointment.start) <= new Date();

  async function change(status: AppointmentStatus) {
    const updated = await run(() => api.setAppointmentStatus(appointment.id, status));
    if (updated) onChanged(`${appointment.confirmationId} marked ${humanize(status).toLowerCase()}.`);
  }

  return (
    <tr>
      <td>{appointment.patientName || "—"}</td>
      <td>
        <Link className="mono" to={`/patients/${appointment.patientToken}`}>
          {appointment.patientToken}
        </Link>
      </td>
      <td>{gapLabel(appointment.careGapCode)}</td>
      <td className="nowrap">{formatDayLong(appointment.start)}</td>
      <td className="nowrap">{formatClock(appointment.start)}</td>
      <td>{humanize(appointment.visitMode)}</td>
      <td>
        <StatusBadge value={appointment.status} />
      </td>
      <td className="mono">
        {appointment.confirmationId}
        {appointment.bookedInConversationId && (
          <>
            <br />
            <Link className="muted" to={`/conversations/${appointment.bookedInConversationId}`}>
              Booked by the agent
            </Link>
          </>
        )}
      </td>
      <td>
        {active && can(user.role, "manageAppointments") && !confirmingCancel && (
          <div className="row-actions">
            {visitTimeCome &&
              OUTCOMES.map((next) => (
                <button
                  key={next.status}
                  type="button"
                  className="btn btn-sm"
                  disabled={pending}
                  aria-label={`${next.label} ${appointment.confirmationId}`}
                  onClick={() => void change(next.status)}
                >
                  {next.label}
                </button>
              ))}
            <button
              type="button"
              className="btn btn-sm"
              disabled={pending}
              aria-label={`Cancel ${appointment.confirmationId}`}
              onClick={() => setConfirmingCancel(true)}
            >
              Cancel
            </button>
          </div>
        )}
        {active && confirmingCancel && (
          <div role="group" aria-label={`Confirm cancelling ${appointment.confirmationId}`}>
            <p>
              <strong>Cancel this visit?</strong> The time is freed for others and the care gap reopens.
            </p>
            <div className="row-actions">
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={pending}
                onClick={async () => {
                  await change("cancelled");
                  setConfirmingCancel(false);
                }}
              >
                Yes, cancel the visit
              </button>
              <button type="button" className="btn btn-sm" disabled={pending} onClick={() => setConfirmingCancel(false)}>
                Keep it
              </button>
            </div>
          </div>
        )}
        {active && !visitTimeCome && can(user.role, "manageAppointments") && !confirmingCancel && (
          <p className="muted">Attended or no-show after the visit time.</p>
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </td>
    </tr>
  );
}
