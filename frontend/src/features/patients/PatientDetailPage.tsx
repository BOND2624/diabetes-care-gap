import { useCallback } from "react";
import { Link, useParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type {
  Appointment,
  AppointmentStatus,
  CallAttempt,
  CareGap,
  CareGapStatus,
  PatientCampaign,
} from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { StatusBadge } from "../../components/StatusBadge";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import { formatDate, formatDateTime, humanize } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";

const GAP_STATUSES: CareGapStatus[] = ["open", "appointment_pending", "closed"];

export function PatientDetailPage() {
  const api = useApi();
  const { patientToken = "" } = useParams();
  const load = useCallback(async () => {
    const [patient, gaps, history, appointments, campaigns] = await Promise.all(
      [
        api.getPatient(patientToken),
        api.listCareGaps(patientToken),
        api.getCallHistory(patientToken),
        api.listAppointments({ patientToken }),
        api.listPatientCampaigns(patientToken),
      ],
    );
    return { patient, gaps, history, appointments, campaigns };
  }, [api, patientToken]);
  const { state, reload, refresh } = useAsync(load);

  return (
    <AsyncView state={state} onRetry={reload} loadingLabel="Loading patient">
      {({ patient, gaps, history, appointments, campaigns }) => (
        <>
          <PageHeader
            title={patient.fullName}
            description={`MRN ${patient.id} · Synthetic patient record.`}
            leading={
              <span className="record-avatar" aria-hidden="true">
                {initialsOf(patient.fullName)}
              </span>
            }
            meta={
              <span className="chip" aria-hidden="true">
                <Icon name="heartPulse" size={13} />
                {openGapCount(gaps)} open care{" "}
                {openGapCount(gaps) === 1 ? "gap" : "gaps"}
              </span>
            }
          />
          <section className="card" aria-label="Patient details">
            <h2>Patient details</h2>
            <dl className="details details-columns">
              <div>
                <dt>Full name</dt>
                <dd>{patient.fullName}</dd>
              </div>
              <div>
                <dt>MRN</dt>
                <dd className="mono">{patient.id}</dd>
              </div>
              <div>
                <dt>Hospital</dt>
                <dd>{patient.hospital || "—"}</dd>
              </div>
              <div>
                <dt>Phone</dt>
                {/* Read-only: patient details come from the source data. */}
                <dd className="mono">{patient.phoneNumber}</dd>
              </div>
              <div>
                <dt>Date of birth</dt>
                <dd className="mono">{patient.dateOfBirth}</dd>
              </div>
              <div>
                <dt>ZIP code</dt>
                <dd className="mono">{patient.zipCode}</dd>
              </div>
              <div>
                <dt>Calling window</dt>
                <dd>
                  {callingWindow(
                    patient.callingWindowStart,
                    patient.callingWindowEnd,
                  )}
                </dd>
              </div>
            </dl>
          </section>
          <CareGapsCard gaps={gaps} onChanged={refresh} />
          <CampaignsCard campaigns={campaigns} />
          <AppointmentsCard campaigns={campaigns} appointments={appointments} />
          <CallHistory history={history} />
        </>
      )}
    </AsyncView>
  );
}

/** Display helpers for the record header (visual only). */
function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const first = parts[0]?.[0] ?? "";
  const last = parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? "") : "";
  return (first + last).toUpperCase() || "?";
}

/** The patient's own calling hours; calls also stay inside the campaign's window. */
function callingWindow(start: string | null, end: string | null): string {
  return start && end ? `${start} – ${end}` : "No preference (campaign hours)";
}

function openGapCount(gaps: CareGap[]): number {
  return gaps.filter((gap) => gap.status !== "closed").length;
}

/** What happened at a past visit, in the words used on the Appointments page. */
const VISIT_RESULT: Record<AppointmentStatus, string> = {
  pending: "Not recorded",
  booked: "Not recorded",
  completed: "Attended",
  no_show: "No-show",
  cancelled: "Cancelled",
};

/** A completed campaign, with its appointments, moves from the current cards to the history. */
const isPast = (row: PatientCampaign) => row.campaignStatus === "completed";

function pastCampaignIds(campaigns: PatientCampaign[]): Set<string> {
  return new Set(campaigns.filter(isPast).map((row) => row.campaignId));
}

function AppointmentList({
  appointments,
  empty,
}: {
  appointments: Appointment[];
  empty: string;
}) {
  if (appointments.length === 0) return <p className="muted">{empty}</p>;
  return (
    <ul className="timeline">
      {appointments.map((appointment) => (
        <li key={appointment.id}>
          {formatDateTime(appointment.start)} · <StatusBadge value={appointment.status} />{" "}
          <span className="muted">{appointment.confirmationId}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * The patient's campaigns: the current ones, then a "Past campaigns" dropdown (closed by
 * default) with the completed ones. Shown for every patient, including a new one.
 */
function CampaignsCard({ campaigns }: { campaigns: PatientCampaign[] }) {
  const current = campaigns.filter((row) => !isPast(row));
  const past = campaigns.filter(isPast);
  return (
    <section className="card" aria-label="Campaigns">
      <h2>Campaigns</h2>
      <div className="card-split">
        <div>
          {current.length === 0 ? (
            <p className="muted">Not in any current campaign.</p>
          ) : (
            <ul className="timeline">
              {current.map((row) => (
                <li key={row.campaignId}>
                  <Link to={`/campaigns/${row.campaignId}`}>
                    {row.campaignName}
                  </Link>{" "}
                  · <StatusBadge value={row.campaignStatus} />{" "}
                  <span className="muted">
                    {humanize(row.eligibilityStatus)} ·{" "}
                    {humanize(row.workflowStatus)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <details className="sub-dropdown" aria-label="Past campaigns">
          <summary>Past campaigns ({past.length})</summary>
          {past.length === 0 ? (
            <p className="muted">No past campaigns yet.</p>
          ) : (
            <ul className="timeline">
              {past.map((row) => (
                <li key={row.campaignId}>
                  <Link to={`/campaigns/${row.campaignId}`}>
                    {row.campaignName}
                  </Link>{" "}
                  · <StatusBadge value={row.campaignStatus} />
                </li>
              ))}
            </ul>
          )}
        </details>
      </div>
    </section>
  );
}

/**
 * The patient's appointments: those of current campaigns, then a "Past appointments" dropdown
 * (closed by default) with the visits of completed campaigns.
 */
function AppointmentsCard({
  campaigns,
  appointments,
}: {
  campaigns: PatientCampaign[];
  appointments: Appointment[];
}) {
  const gapLabel = useCareGapLabels();
  const pastIds = pastCampaignIds(campaigns);
  const current = appointments.filter(
    (appointment) => !pastIds.has(appointment.campaignId),
  );
  const past = appointments.filter((appointment) =>
    pastIds.has(appointment.campaignId),
  );
  return (
    <section className="card" aria-label="Appointments">
      <h2>Appointments</h2>
      <div className="card-split">
        <AppointmentList
          appointments={current}
          empty="No current appointments."
        />
        <details
          className="sub-dropdown sub-dropdown-wide"
          aria-label="Past appointments"
        >
          <summary>Past appointments ({past.length})</summary>
          {past.length === 0 ? (
            <p className="muted">No past appointments yet.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <caption className="sr-only">Past appointments</caption>
                <thead>
                  <tr>
                    <th scope="col">Test</th>
                    <th scope="col">Date and time</th>
                    <th scope="col">Result</th>
                    <th scope="col">How it was booked</th>
                  </tr>
                </thead>
                <tbody>
                  {past.map((appointment) => (
                    <tr key={appointment.id}>
                      <td>
                        <strong>{gapLabel(appointment.careGapCode)}</strong>
                      </td>
                      <td>{formatDateTime(appointment.start)}</td>
                      <td>
                        <span className={`badge badge-${appointment.status}`}>
                          {VISIT_RESULT[appointment.status]}
                        </span>
                      </td>
                      <td>
                        {appointment.bookedInConversationId
                          ? "By the voice agent during the call"
                          : "By a staff member"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </details>
      </div>
    </section>
  );
}

function CareGapsCard({
  gaps,
  onChanged,
}: {
  gaps: CareGap[];
  onChanged: () => void;
}) {
  const api = useApi();
  const user = useCurrentUser();
  const gapLabel = useCareGapLabels();
  const { pending, error, run } = useAction();
  const canEdit = can(user.role, "editCareGaps");

  async function change(gap: CareGap, status: CareGapStatus) {
    if (await run(() => api.setCareGapStatus(gap.id, status))) onChanged();
  }

  return (
    <section className="card" aria-label="Care gaps">
      <h2>Care gaps</h2>
      {error && <Banner variant="error">{error}</Banner>}
      <div className="table-scroll">
        <table>
          <caption className="sr-only">Care gaps</caption>
          <thead>
            <tr>
              <th scope="col">Care gap</th>
              <th scope="col">Due</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {gaps.map((gap) => (
              <tr key={gap.id}>
                <td>{gapLabel(gap.code)}</td>
                <td>{gap.dueDate ? formatDate(gap.dueDate) : "—"}</td>
                <td>
                  {canEdit ? (
                    <select
                      aria-label={`Status for ${gapLabel(gap.code)}`}
                      value={gap.status}
                      disabled={pending}
                      onChange={(event) =>
                        void change(gap, event.target.value as CareGapStatus)
                      }
                    >
                      {GAP_STATUSES.map((status) => (
                        <option key={status} value={status}>
                          {humanize(status)}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <StatusBadge value={gap.status} />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Every call to the patient, newest first, with what the patient raised. */
export function CallHistory({ history }: { history: CallAttempt[] }) {
  return (
    <section className="card" aria-label="Call history">
      <h2>Call history</h2>
      {history.length === 0 ? (
        <p className="muted">No calls yet.</p>
      ) : (
        <ol className="timeline">
          {history.map((attempt) => (
            <li key={attempt.id} className="card">
              <div className="item-header">
                <strong>{formatDateTime(attempt.attemptedAt)}</strong>
                {attempt.outcome && <StatusBadge value={attempt.outcome} />}
              </div>
              <dl className="details">
                <dt>Campaign</dt>
                <dd>{attempt.campaignName}</dd>
                <dt>Result</dt>
                <dd>
                  {attempt.outcomeLabel ??
                    humanize(attempt.callResult ?? "unknown")}
                  {attempt.verified && " · identity verified"}
                </dd>
                {attempt.barriers.length > 0 && (
                  <>
                    <dt>Barriers</dt>
                    <dd>{attempt.barriers.join(", ")}</dd>
                  </>
                )}
                {attempt.escalations.length > 0 && (
                  <>
                    <dt>Escalated to</dt>
                    <dd>{attempt.escalations.join(", ")}</dd>
                  </>
                )}
                {attempt.nextAction && (
                  <>
                    <dt>Next action</dt>
                    <dd>{attempt.nextAction}</dd>
                  </>
                )}
              </dl>
              {attempt.conversationId && (
                <Link to={`/conversations/${attempt.conversationId}`}>
                  Read the conversation
                </Link>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
