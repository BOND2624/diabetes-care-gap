import { useCallback, useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type {
  AddPatientsResult,
  Campaign,
  CampaignCapacity,
  CampaignMember,
  CampaignSaved,
  EligiblePatient,
  RejectedPatient,
  ScenarioInfo,
  ServiceCapacity,
} from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { StatusBadge } from "../../components/StatusBadge";
import { Tabs } from "../../components/Tabs";
import { useAction } from "../../hooks/useAction";
import { useAsync, type AsyncState } from "../../hooks/useAsync";
import { formatDate, humanize, reasonLabel } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { AgentCallPlan } from "./AgentCallPlan";
import { localToday } from "./campaignValidation";
import { CampaignPageSkeleton, DetailsSkeleton } from "./CampaignSkeletons";
import { useCareGapLabels } from "./useCareGapLabels";

export function CampaignDetailPage() {
  const api = useApi();
  const { campaignId = "" } = useParams();
  const load = useCallback(async () => {
    const [campaign, members] = await Promise.all([api.getCampaign(campaignId), api.listCampaignMembers(campaignId)]);
    return { campaign, members };
  }, [api, campaignId]);
  const { state, reload, refresh } = useAsync(load);
  const loadCapacity = useCallback(() => api.getCampaignCapacity(campaignId), [api, campaignId]);
  const capacity = useAsync(loadCapacity);
  // The agent call plan follows every change on the page (patients added, removed, paused...).
  const [planVersion, setPlanVersion] = useState(0);
  const refreshAll = useCallback(() => {
    refresh();
    capacity.refresh();
    setPlanVersion((version) => version + 1);
  }, [refresh, capacity]);

  // Placeholders shaped like the screen while it first loads; errors still go to AsyncView.
  if (state.status === "loading") return <CampaignPageSkeleton />;

  return (
    <AsyncView state={state} onRetry={reload} loadingLabel="Loading campaign">
      {({ campaign, members }) => (
        <CampaignView
          campaign={campaign}
          members={members}
          capacity={capacity.state}
          onCapacityRetry={capacity.reload}
          onChanged={refreshAll}
          planVersion={planVersion}
        />
      )}
    </AsyncView>
  );
}

function CampaignView({
  campaign,
  members,
  capacity,
  onCapacityRetry,
  onChanged,
  planVersion,
}: {
  campaign: Campaign;
  members: CampaignMember[];
  capacity: AsyncState<CampaignCapacity>;
  onCapacityRetry: () => void;
  onChanged: () => void;
  planVersion: number;
}) {
  const gapLabel = useCareGapLabels();
  const location = useLocation();
  // Patients the server did not take: from creating or editing the campaign (passed along by
  // the form), or from the Admin's last Change patients.
  const [changeRejected, setChangeRejected] = useState<RejectedPatient[] | null>(null);
  const rejected =
    changeRejected ?? (location.state as { rejected?: RejectedPatient[] } | null)?.rejected ?? [];
  const selectedCount = members.filter((member) => member.status === "eligible").length;
  const decision = useDraftDecision(campaign, selectedCount, onChanged);
  const [adding, setAdding] = useState(false);
  // Before the campaign calls anyone the Admin changes its list; afterwards adds or removes.
  const reviewing = AWAITING_DECISION.has(campaign.status);

  /** The panel opens in the Members section: bring it into view (the alert above is far up). */
  function openAdding() {
    setAdding(true);
    requestAnimationFrame(() =>
      document.getElementById(MEMBERS_SECTION_ID)?.scrollIntoView?.({ behavior: "smooth", block: "start" }),
    );
  }

  const addPanel =
    adding && reviewing ? (
      <SelectionPanel
        campaign={campaign}
        onClose={() => setAdding(false)}
        onSaved={(saved) => {
          setAdding(false);
          setChangeRejected(saved.rejected);
          onChanged();
        }}
      />
    ) : adding && !reviewing && capacity.status === "success" ? (
      <AddPatientsPanel
        campaign={campaign}
        remainingCapacity={capacity.data.remainingCapacity}
        onClose={() => setAdding(false)}
        onAdded={() => {
          setAdding(false);
          onChanged();
        }}
      />
    ) : null;

  return (
    <>
      <PageHeader
        title={campaign.name}
        description={`${formatDate(campaign.startDate)} – ${formatDate(campaign.endDate)}`}
        actions={
          <div className="header-actions">
            <StatusBadge value={campaign.status} />
            {decision.buttons}
          </div>
        }
      />
      <SlotsAvailableAlert
        campaign={campaign}
        capacity={capacity}
        reviewing={reviewing}
        adding={adding}
        onAdd={openAdding}
      />
      <RejectedPatientsAlert rejected={rejected} selectedCount={selectedCount} />
      {campaign.sendBackReason && (
        <Banner variant="warning">
          Rejected by an Admin: {campaign.sendBackReason} Edit the draft; an Admin then approves it.
        </Banner>
      )}
      {decision.panel}
      {/* No Actions card (removed on review): only Edit, Approve and Reject, beside the status. */}
      {campaign.mode === "automated" && (
        <Banner variant="info">
          Automated campaign: once it runs, at each planned time the agent talks on its own to a simulated patient
          played by an AI model, following that patient's scenario (see Patients below). The calls, outcomes,
          callbacks, Worklist items and visits are saved like any other.
        </Banner>
      )}
      <section className="card" aria-label="Campaign details">
        <h2>Campaign details</h2>
        {campaign.description && <p className="campaign-description">{campaign.description}</p>}
        <dl className="details details-columns">
          <div>
            <dt>Care gap</dt>
            <dd>{campaign.careGapCodes.map(gapLabel).join(", ")}</dd>
          </div>
          <div>
            <dt>Calling window</dt>
            <dd>
              {campaign.callingWindowStart} – {campaign.callingWindowEnd}
            </dd>
          </div>
          <div>
            <dt>Maximum calls per patient</dt>
            <dd>{campaign.maxAttempts}</dd>
          </div>
          <div>
            <dt>Calls</dt>
            <dd>{campaign.mode === "automated" ? "Automated (simulated patients)" : "Normal"}</dd>
          </div>
          <div>
            <dt>Created by</dt>
            <dd>{campaign.createdBy}</dd>
          </div>
        </dl>
        {/* "Approved by" and the dashboard link were removed on review. */}
        <p className="card-links">
          <Link to={`/conversations?campaign=${campaign.id}`}>View this campaign's conversations</Link>
        </p>
      </section>
      <CapacityPanel campaign={campaign} capacity={capacity} onRetry={onCapacityRetry} onChanged={onChanged} />
      {campaign.status !== "completed" && <AgentCallPlan campaignId={campaign.id} version={planVersion} />}
      <MembersSection
        members={members}
        campaign={campaign}
        schedule={
          capacity.status === "success"
            ? {
                over: !capacity.data.canSchedule,
                withSlot: new Set(capacity.data.schedulableMemberIds),
                withoutSlot: new Set(capacity.data.unscheduledMemberIds),
              }
            : null
        }
        onChanged={onChanged}
        actions={
          <AddPatientsControl
            campaign={campaign}
            selectedCount={selectedCount}
            capacity={capacity}
            reviewing={reviewing}
            open={adding}
            onOpen={openAdding}
          />
        }
        panel={addPanel}
      />
    </>
  );
}

const MEMBERS_SECTION_ID = "campaign-members";

/**
 * After saving the list: who the server did not take. Patients who did not fit because the
 * free appointment slots ran out get their own alert (the first ones in the list were taken).
 */
function RejectedPatientsAlert({ rejected, selectedCount }: { rejected: RejectedPatient[]; selectedCount: number }) {
  const noSlot = rejected.filter((row) => row.reason === "no_free_slot");
  const other = rejected.filter((row) => row.reason !== "no_free_slot");
  const tokens = (rows: RejectedPatient[]) => rows.map((row) => row.patientToken).join(", ");
  return (
    <>
      {noSlot.length > 0 && (
        <Banner variant="warning">
          <strong>
            Not enough free appointment slots: {noSlot.length} selected{" "}
            {noSlot.length === 1 ? "patient was" : "patients were"} not added.
          </strong>{" "}
          There {selectedCount === 1 ? "was" : "were"} only enough slots for {selectedCount}{" "}
          {selectedCount === 1 ? "patient" : "patients"}, so the first {selectedCount} in the list{" "}
          {selectedCount === 1 ? "was" : "were"} added. Not added: {tokens(noSlot)}. An Admin can add slots and then add
          them with Add Patients.
        </Banner>
      )}
      {other.length > 0 && (
        <Banner variant="warning">
          {other.length} selected {other.length === 1 ? "patient was" : "patients were"} not added after the server's
          check: {other.map((row) => `${row.patientToken} (${reasonLabel(row.reason)})`).join(", ")}.
        </Banner>
      )}
    </>
  );
}

export const NO_CAPACITY_MESSAGE =
  "Additional patients cannot be added because no appointment slots are currently available for this care gap and campaign period.";

/**
 * The alert that appointment slots are available: shown whenever this campaign's care gap still
 * has free slots in its dates beyond what its patients need (the capacity is checked again on
 * every visit and after every change). The Admin can act on it; others are told who can.
 */
function SlotsAvailableAlert({
  campaign,
  capacity,
  reviewing,
  adding,
  onAdd,
}: {
  campaign: Campaign;
  capacity: AsyncState<CampaignCapacity>;
  reviewing: boolean;
  adding: boolean;
  onAdd: () => void;
}) {
  const user = useCurrentUser();
  if (campaign.status === "completed" || capacity.status !== "success") return null;
  const room = capacity.data.remainingCapacity;
  if (room <= 0) return null;
  const isAdmin = can(user.role, "approveCampaigns");
  const slots = `${room} appointment ${room === 1 ? "slot is" : "slots are"} available`;
  const patients = `${room} more ${room === 1 ? "patient" : "patients"}`;
  return (
    <Banner variant="success">
      <strong>{slots}</strong> for this campaign's care gap and dates.{" "}
      {isAdmin ? (
        <>
          You can {reviewing ? "select" : "add"} up to {patients}.{" "}
          {!adding && (
            <button type="button" className="btn btn-sm" onClick={onAdd}>
              {reviewing ? "Select patients now" : "Add patients now"}
            </button>
          )}
        </>
      ) : (
        <>Up to {patients} can be added; only the Admin can add them.</>
      )}
    </Banner>
  );
}

export const ONLY_ADMIN_SELECTS =
  "Only the Admin can select or unselect patients: your ticks on the form are a proposal the Admin can change before approving.";

/**
 * Top right of the campaign page: how many patients are selected and the appointment capacity
 * left for more. Only the Admin selects and unselects patients: while reviewing the campaign,
 * Change patients (tick or untick the proposed list); once it calls, Add Patients, which works
 * only while that capacity is above zero (the server checks it again).
 */
function AddPatientsControl({
  campaign,
  selectedCount,
  capacity,
  reviewing,
  open,
  onOpen,
}: {
  campaign: Campaign;
  selectedCount: number;
  capacity: AsyncState<CampaignCapacity>;
  reviewing: boolean;
  open: boolean;
  onOpen: () => void;
}) {
  const user = useCurrentUser();
  if (!can(user.role, "editCampaigns") || campaign.status === "completed") return null;
  const isAdmin = can(user.role, "approveCampaigns");
  const room = capacity.status === "success" ? capacity.data.remainingCapacity : null;
  const disabled = room === null || room <= 0 || open;
  return (
    <div className="add-patients" aria-label="Add patients">
      <p className="add-patients-counts">
        <span>
          Patients selected: <strong>{selectedCount}</strong>
        </span>
        <span>
          Remaining appointment capacity: <strong>{room ?? "…"}</strong>
        </span>
      </p>
      {!isAdmin ? (
        <p className="muted add-patients-note">{ONLY_ADMIN_SELECTS}</p>
      ) : reviewing ? (
        <button type="button" className="btn btn-primary" disabled={open} onClick={onOpen}>
          Change patients
        </button>
      ) : (
        <button
          type="button"
          className="btn btn-primary"
          disabled={disabled}
          title={room === 0 ? NO_CAPACITY_MESSAGE : undefined}
          aria-describedby={room === 0 ? `no-capacity-${campaign.id}` : undefined}
          onClick={onOpen}
        >
          Add Patients
        </button>
      )}
      {isAdmin && !reviewing && room === 0 && (
        <p className="muted add-patients-note" id={`no-capacity-${campaign.id}`}>
          {NO_CAPACITY_MESSAGE}
        </p>
      )}
    </div>
  );
}

/**
 * The Admin's selection while reviewing a campaign: every patient with its care gap open, the
 * coordinator's proposal ticked. The Admin ticks and unticks; at least one must stay ticked.
 */
function SelectionPanel({
  campaign,
  onClose,
  onSaved,
}: {
  campaign: Campaign;
  onClose: () => void;
  onSaved: (saved: CampaignSaved) => void;
}) {
  const api = useApi();
  const load = useCallback(() => api.listCampaignCandidates(campaign.id), [api, campaign.id]);
  const { state, reload } = useAsync(load);
  const { pending, error, run } = useAction();
  const [changes, setChanges] = useState<Map<string, boolean>>(() => new Map());

  function ticked(row: EligiblePatient): boolean {
    return changes.get(row.patientToken) ?? row.isMember;
  }

  function toggle(patientToken: string, on: boolean) {
    setChanges((current) => new Map(current).set(patientToken, on));
  }

  async function save(rows: EligiblePatient[]) {
    const chosen = rows.filter(ticked).map((row) => row.patientToken);
    const saved = await run(() => api.setCampaignSelection(campaign.id, chosen));
    if (saved) onSaved(saved);
  }

  return (
    <section className="card add-patients-panel" aria-label="Change the campaign's patients">
      <div className="item-header">
        <h2>Change patients</h2>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="muted">
        The ticked patients are the coordinator's proposal. Tick or untick patients; the agent calls exactly the ticked
        ones once you approve. At least one must stay ticked.
      </p>
      {error && <Banner variant="error">{error}</Banner>}
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading the patients with this care gap">
        {(rows) => {
          const shown = rows.filter((row) => row.eligible);
          const count = shown.filter(ticked).length;
          if (shown.length === 0) return <p className="muted">No eligible patient has this care gap open.</p>;
          return (
            <>
              <div className="table-scroll eligible-list">
                <table>
                  <caption className="sr-only">Patients the campaign can call</caption>
                  <thead>
                    <tr>
                      <th scope="col" className="check-cell">
                        <span className="sr-only">Select</span>
                      </th>
                      <th scope="col">MRN</th>
                      <th scope="col">Full name</th>
                      <th scope="col">Hospital</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((row) => {
                      const pickable = row.selectable || row.isMember;
                      return (
                        <tr key={row.patientToken} className={pickable ? undefined : "row-disabled"}>
                          <td className="check-cell">
                            <input
                              type="checkbox"
                              aria-label={`Select ${row.patientToken} ${row.fullName}`}
                              checked={ticked(row)}
                              disabled={!pickable}
                              onChange={(event) => toggle(row.patientToken, event.target.checked)}
                            />
                          </td>
                          <td className="mono">{row.patientToken}</td>
                          <td>
                            {row.fullName}
                            {row.enrolledIn && <span className="muted"> · already in “{row.enrolledIn}”</span>}
                          </td>
                          <td>{row.hospital || "—"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {count === 0 && <p className="field-error">Select at least one patient.</p>}
              <div className="form-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={pending || count === 0}
                  onClick={() => void save(rows)}
                >
                  {pending ? "Saving…" : `Save selection (${count} ${count === 1 ? "patient" : "patients"})`}
                </button>
              </div>
            </>
          );
        }}
      </AsyncView>
    </section>
  );
}

/**
 * The patients who can still join (eligible, not in another active campaign for this care gap,
 * not already members), one checkbox each, never more than the capacity left.
 */
function AddPatientsPanel({
  campaign,
  remainingCapacity,
  onClose,
  onAdded,
}: {
  campaign: Campaign;
  remainingCapacity: number;
  onClose: () => void;
  onAdded: () => void;
}) {
  const api = useApi();
  const load = useCallback(() => api.listCampaignCandidates(campaign.id), [api, campaign.id]);
  const { state, reload } = useAsync(load);
  const { pending, error, run } = useAction();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [result, setResult] = useState<AddPatientsResult | null>(null);
  const full = selected.size >= remainingCapacity;

  function toggle(patientToken: string, on: boolean) {
    const next = new Set(selected);
    if (on) next.add(patientToken);
    else next.delete(patientToken);
    setSelected(next);
  }

  async function add() {
    const added = await run(() => api.addCampaignPatients(campaign.id, [...selected]));
    if (!added) return;
    setResult(added);
    if (added.added > 0 && added.rejected.length === 0) onAdded();
  }

  return (
    <section className="card add-patients-panel" aria-label="Add patients to the campaign">
      <div className="item-header">
        <h2>Add Patients</h2>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="muted">
        Up to <strong>{remainingCapacity}</strong> more {remainingCapacity === 1 ? "patient" : "patients"} can be added:
        that is how many free appointment slots are left for this care gap in the campaign's dates.
      </p>
      {error && <Banner variant="error">{error}</Banner>}
      {result && result.rejected.length > 0 && (
        <Banner variant="warning">
          Added {result.added}. Not added: {result.rejected.map((row) => `${row.patientToken} (${reasonLabel(row.reason)})`).join(", ")}.
        </Banner>
      )}
      <AsyncView state={state} onRetry={reload} loadingLabel="Finding patients who can be added">
        {(rows) => {
          const candidates = rows.filter((row) => row.eligible && !row.isMember);
          if (candidates.length === 0) {
            return <p className="muted">No other eligible patient has this care gap open.</p>;
          }
          return (
            <>
              <div className="table-scroll eligible-list">
                <table>
                  <caption className="sr-only">Patients who can be added</caption>
                  <thead>
                    <tr>
                      <th scope="col" className="check-cell">
                        <span className="sr-only">Select</span>
                      </th>
                      <th scope="col">MRN</th>
                      <th scope="col">Full name</th>
                      <th scope="col">Hospital</th>
                    </tr>
                  </thead>
                  <tbody>
                    {candidates.map((row) => {
                      const ticked = selected.has(row.patientToken);
                      return (
                        <tr key={row.patientToken} className={row.selectable ? undefined : "row-disabled"}>
                          <td className="check-cell">
                            <input
                              type="checkbox"
                              aria-label={`Add ${row.patientToken} ${row.fullName}`}
                              checked={ticked}
                              disabled={!row.selectable || (!ticked && full)}
                              onChange={(event) => toggle(row.patientToken, event.target.checked)}
                            />
                          </td>
                          <td className="mono">{row.patientToken}</td>
                          <td>
                            {row.fullName}
                            {row.enrolledIn && <span className="muted"> · already in “{row.enrolledIn}”</span>}
                          </td>
                          <td>{row.hospital || "—"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {full && remainingCapacity > 0 && (
                <p className="muted">The capacity left is used up by the patients you selected.</p>
              )}
              <div className="form-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={pending || selected.size === 0}
                  onClick={() => void add()}
                >
                  {pending ? "Adding…" : `Add ${selected.size || ""} ${selected.size === 1 ? "patient" : "patients"}`}
                </button>
              </div>
            </>
          );
        }}
      </AsyncView>
    </section>
  );
}

/**
 * The one message saying whether every patient who still needs a visit can get a slot of the
 * right kind. A non-Admin, who cannot add slots, is told to ask an Admin.
 */
function CapacityMessage({ capacity, isAdmin }: { capacity: CampaignCapacity; isAdmin: boolean }) {
  const { needingVisit, schedulable, remaining } = capacity;
  if (needingVisit === 0) return null;
  if (remaining > 0) {
    return (
      <Banner variant="warning">
        <strong>
          {remaining} {remaining === 1 ? "patient has" : "patients have"} no slot.
        </strong>{" "}
        {schedulable} of {needingVisit} patients still needing a visit can be booked.
        {!isAdmin && " Ask an Admin to add slots of the kind that is short."}
      </Banner>
    );
  }
  return (
    <Banner variant="success">
      <strong>Enough slots.</strong> All {needingVisit} patients still needing a visit can be booked.
    </Banner>
  );
}

/**
 * Schedule availability: patients who still need a visit (not booked, refused or finished)
 * against free slots of the right kind (eye clinic, primary care) in the campaign's remaining
 * days, after what other approved or running campaigns need. When a kind of visit runs short,
 * the Admin can open more slots of that kind right here.
 */
function CapacityPanel({
  campaign,
  capacity,
  onRetry,
  onChanged,
}: {
  campaign: Campaign;
  capacity: AsyncState<CampaignCapacity>;
  onRetry: () => void;
  onChanged: () => void;
}) {
  const api = useApi();
  const user = useCurrentUser();
  const { pending, error, run } = useAction();
  const [notice, setNotice] = useState<string | null>(null);
  const isAdmin = can(user.role, "approveCampaigns");

  async function addSlots(row: ServiceCapacity) {
    setNotice(null);
    const added = await run(() => api.addCampaignSlots(campaign.id, row.service, row.shortfall));
    if (added !== undefined) {
      setNotice(`${added} ${row.label} slots added.`);
      onChanged();
    }
  }

  return (
    <section className="card" aria-label="Schedule availability">
      <h2>Schedule availability</h2>
      {capacity.status === "loading" && (
        <div role="status">
          <span className="sr-only">Checking the time duration, call slots and patient list…</span>
          <DetailsSkeleton rows={5} />
        </div>
      )}
      {capacity.status === "error" && (
        <p className="field-error">
          Could not check slot availability.{" "}
          <button type="button" className="btn" onClick={onRetry}>
            Try again
          </button>
        </p>
      )}
      {capacity.status === "success" && !capacity.data.canSchedule && (
        <p className="muted">
          {closedEarly(campaign) ? (
            "This campaign is completed, so no more visits are booked for it."
          ) : (
            <>
              This campaign's dates have ended ({formatDate(campaign.startDate)} – {formatDate(campaign.endDate)}), so
              no more visits are booked for it.
            </>
          )}
        </p>
      )}
      {capacity.status === "success" && capacity.data.canSchedule && (
        <>
          <CapacityMessage capacity={capacity.data} isAdmin={isAdmin} />
          <dl className="stat-tiles">
            <div>
              <dt>Still need a visit</dt>
              <dd>
                {capacity.data.needingVisit}
                <span className="muted"> of {capacity.data.eligible} eligible</span>
              </dd>
            </div>
            <div>
              <dt>Free slots that fit</dt>
              <dd>{capacity.data.availableSlots}</dd>
            </div>
            <div>
              <dt>Can be booked</dt>
              <dd>{capacity.data.schedulable}</dd>
            </div>
            <div className={capacity.data.remaining > 0 ? "stat-tile-alert" : undefined}>
              <dt>Short by</dt>
              <dd>{capacity.data.remaining}</dd>
            </div>
          </dl>
          {capacity.data.needingVisit > 0 && (
            <span
              className={`meter ${capacity.data.remaining > 0 ? "meter-warning" : "meter-success"}`}
              style={{ marginTop: "1rem" }}
              aria-hidden="true"
            >
              <span
                style={{ width: `${Math.min(100, (capacity.data.schedulable / capacity.data.needingVisit) * 100)}%` }}
              />
            </span>
          )}
          {error && <Banner variant="error">{error}</Banner>}
          {notice && <Banner variant="success">{notice}</Banner>}
          {capacity.data.services.length > 0 && (
            <div className="table-scroll">
              <table>
                <caption className="sr-only">Slots by kind of visit</caption>
                <thead>
                  <tr>
                    <th scope="col">Kind of visit</th>
                    <th scope="col">Need a visit</th>
                    <th scope="col">Free slots</th>
                    <th scope="col">Held for other campaigns</th>
                    <th scope="col">Short by</th>
                    {isAdmin && <th scope="col">Actions</th>}
                  </tr>
                </thead>
                <tbody>
                  {capacity.data.services.map((row) => (
                    <tr key={row.service}>
                      <td>{row.label}</td>
                      <td>{row.needing}</td>
                      <td>{row.freeSlots}</td>
                      <td>{row.neededByOtherCampaigns}</td>
                      <td>{row.shortfall > 0 ? <strong>{row.shortfall}</strong> : 0}</td>
                      {isAdmin && (
                        <td>
                          {row.shortfall > 0 && (
                            <button type="button" className="btn btn-sm" disabled={pending} onClick={() => void addSlots(row)}>
                              {pending ? "Adding…" : `Add ${row.shortfall} ${row.label} slots`}
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** Statuses an Admin decides on: a draft (and older submitted/approved campaigns). */
const AWAITING_DECISION = new Set(["draft", "submitted", "approved"]);

/**
 * Edit for a draft; for the Admin, Approve (which starts it) and Reject with a reason. Returns
 * the buttons (shown beside the status) and the panel under the header (reason form, messages).
 */
function useDraftDecision(campaign: Campaign, eligibleCount: number, onChanged: () => void) {
  const api = useApi();
  const user = useCurrentUser();
  const { pending, error, run } = useAction();
  const [rejecting, setRejecting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const navigate = useNavigate();
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | null>(null);

  const waiting = AWAITING_DECISION.has(campaign.status);
  const isAdmin = can(user.role, "approveCampaigns");
  const canEdit = can(user.role, "editCampaigns") && campaign.status === "draft";

  async function approve() {
    setNotice(null);
    if (await run(() => api.approveAndStartCampaign(campaign.id))) {
      setNotice("Campaign approved: it is running. Calls begin on its start date, inside the calling window.");
      onChanged();
    }
  }

  async function deleteIt() {
    const deleted = await run(async () => {
      await api.deleteCampaign(campaign.id);
      return true;
    });
    if (deleted) navigate("/campaigns");
  }

  async function reject(event: FormEvent) {
    event.preventDefault();
    if (!reason.trim()) {
      setReasonError("Say why the campaign is rejected.");
      return;
    }
    setReasonError(undefined);
    if (await run(() => api.rejectCampaign(campaign.id, reason.trim()))) {
      setNotice("Campaign rejected. The coordinator sees the reason and can edit the draft.");
      setRejecting(false);
      setReason("");
      onChanged();
    }
  }

  const buttons = (
    <>
      {canEdit && (
        <Link className="btn" to={`/campaigns/${campaign.id}/edit`}>
          Edit
        </Link>
      )}
      {isAdmin && waiting && (
        <>
          <button
            type="button"
            className="btn btn-primary"
            disabled={pending || eligibleCount === 0}
            onClick={() => void approve()}
          >
            Approve
          </button>
          <button type="button" className="btn" disabled={pending || rejecting} onClick={() => setRejecting(true)}>
            Reject
          </button>
        </>
      )}
      {isAdmin && (
        <button type="button" className="btn btn-danger" disabled={pending || deleting} onClick={() => setDeleting(true)}>
          Delete
        </button>
      )}
    </>
  );

  const panel = (
    <>
      {error && <Banner variant="error">{error}</Banner>}
      {notice && <Banner variant="success">{notice}</Banner>}
      {isAdmin && waiting && eligibleCount === 0 && (
        <Banner variant="warning">Nobody is eligible for this campaign's care gap, so it cannot be approved.</Banner>
      )}
      {!isAdmin && waiting && !campaign.sendBackReason && (
        <p className="muted">Waiting for an Admin to approve this campaign (which starts it) or reject it.</p>
      )}
      {deleting && (
        <section className="card inline-form" aria-label="Delete the campaign">
          <p>
            <strong>Delete {campaign.name}?</strong> This permanently removes the campaign, its patient list, every call
            and conversation, its Worklist items and its booked visits (their appointment slots become free again).
            Patients and slots stay. It can't be undone.
          </p>
          <div className="form-actions">
            <button type="button" className="btn btn-danger" disabled={pending} onClick={() => void deleteIt()}>
              {pending ? "Deleting…" : "Delete the campaign"}
            </button>
            <button type="button" className="btn" disabled={pending} onClick={() => setDeleting(false)}>
              Cancel
            </button>
          </div>
        </section>
      )}
      {rejecting && (
        <form className="card inline-form" onSubmit={reject} aria-label="Reject" noValidate>
          <FormField label="Reason for rejecting" error={reasonError}>
            {(props) => <textarea {...props} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />}
          </FormField>
          <div className="form-actions">
            <button type="submit" className="btn btn-primary" disabled={pending}>
              Reject the campaign
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setRejecting(false);
                setReasonError(undefined);
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
    </>
  );
  return { buttons, panel };
}

/** Completed while its dates still run (rather than its dates having ended). */
function closedEarly(campaign: Campaign): boolean {
  return campaign.status === "completed" && campaign.endDate >= localToday();
}


function MembersSection({
  members,
  campaign,
  schedule,
  onChanged,
  actions,
  panel,
}: {
  members: CampaignMember[];
  campaign: Campaign;
  /**
   * Members still needing a visit, split by whether a slot fits them; null while it is being
   * checked. Anyone in neither set needs no slot: already booked, refused or finished.
   */
  schedule: { over: boolean; withSlot: ReadonlySet<string>; withoutSlot: ReadonlySet<string> } | null;
  onChanged: () => void;
  /** Add Patients (or Change patients): on the right of the patients tab. */
  actions?: ReactNode;
  /** The Add Patients or Change patients panel, when open: just under the tabs. */
  panel?: ReactNode;
}) {
  const api = useApi();
  const user = useCurrentUser();
  const { pending, error, run } = useAction();
  // Only the patients the campaign calls: excluded patients are not shown on the campaign.
  const tab = "eligible";
  const eligible = members.filter((member) => member.status === "eligible");
  const shown = eligible;
  const canPause = can(user.role, "runCampaigns") && campaign.status !== "completed";
  // Only the Admin unselects a patient from a campaign that is calling (Change patients before).
  const canRemove = can(user.role, "approveCampaigns") && campaign.status === "running";
  const [confirming, setConfirming] = useState<string | null>(null);
  const showActions = canPause || canRemove;
  const automated = campaign.mode === "automated";
  const loadScenarios = useCallback(
    () => (automated ? api.listScenarios() : Promise.resolve([] as ScenarioInfo[])),
    [api, automated],
  );
  const scenarios = useAsync(loadScenarios).state;
  const scenarioList = scenarios.status === "success" ? scenarios.data : [];

  async function changeScenario(member: CampaignMember, scenario: string) {
    if (await run(() => api.setMemberScenario(member.id, scenario))) onChanged();
  }

  async function toggle(member: CampaignMember) {
    const next = member.workflowStatus === "open" ? "paused" : "open";
    if (await run(() => api.setMemberWorkflow(member.id, next))) onChanged();
  }

  async function remove(member: CampaignMember) {
    if (await run(() => api.removeCampaignPatients(campaign.id, [member.patientToken]))) {
      setConfirming(null);
      onChanged();
    }
  }

  return (
    <section aria-label="Campaign members" id={MEMBERS_SECTION_ID}>
      <h2>Members</h2>
      {error && <Banner variant="error">{error}</Banner>}
      <Tabs
        label="Members"
        activeId={tab}
        onChange={() => undefined}
        tabs={[{ id: "eligible", label: "Patients", count: eligible.length }]}
        actions={actions}
      >
        {panel}
        {shown.length === 0 ? (
          <p className="muted">
            {members.length === 0 ? "No member list yet. Build it from the actions above." : "Nobody in this group."}
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <caption className="sr-only">{tab === "eligible" ? "Eligible members" : "Excluded members"}</caption>
              <thead>
                <tr>
                  <th scope="col">MRN</th>
                  <th scope="col">{tab === "eligible" ? "Outreach status" : "Reason"}</th>
                  {tab === "eligible" && <th scope="col">Schedule</th>}
                  {tab === "eligible" && <th scope="col">Workflow</th>}
                  {automated && <th scope="col">Scenario</th>}
                  {tab === "eligible" && showActions && <th scope="col">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {shown.map((member) => (
                  <tr key={member.id}>
                    <td>
                      <Link className="mono" to={`/patients/${member.patientToken}`}>
                        {member.patientToken}
                      </Link>
                    </td>
                    <td>
                      {tab === "eligible" ? humanize(member.memberStatus) : reasonLabel(member.exclusionReason ?? "")}
                    </td>
                    {tab === "eligible" && (
                      <td>
                        {schedule === null ? (
                          <span className="muted">Checking…</span>
                        ) : schedule.over ? (
                          // A finished campaign books nothing more: not "no visit needed".
                          <span className="muted">{closedEarly(campaign) ? "Campaign completed" : "Campaign over"}</span>
                        ) : schedule.withSlot.has(member.id) ? (
                          <span className="badge badge-booked">Slot available</span>
                        ) : schedule.withoutSlot.has(member.id) ? (
                          <span className="badge badge-no_show">No slot</span>
                        ) : (
                          <span className="muted">No visit needed</span>
                        )}
                      </td>
                    )}
                    {tab === "eligible" && (
                      <td>
                        <StatusBadge value={member.workflowStatus} />
                      </td>
                    )}
                    {automated && (
                      <td>
                        {canPause && scenarioList.length > 0 ? (
                          <select
                            className="scenario-select"
                            aria-label={`Scenario for ${member.patientToken}`}
                            value={member.scenario ?? ""}
                            disabled={pending}
                            title={scenarioList.find((s) => s.scenario === member.scenario)?.description}
                            onChange={(e) => void changeScenario(member, e.target.value)}
                          >
                            {!member.scenario && <option value="">Given when it starts</option>}
                            {scenarioList.map((info) => (
                              <option key={info.scenario} value={info.scenario}>
                                {info.label}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <span className={member.scenario ? "" : "muted"}>
                            {scenarioList.find((s) => s.scenario === member.scenario)?.label ??
                              (member.scenario ? humanize(member.scenario) : "Given when it starts")}
                          </span>
                        )}
                      </td>
                    )}
                    {tab === "eligible" && showActions && (
                      <td className="row-actions">
                        {canPause && member.workflowStatus !== "closed" && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={pending}
                            aria-label={`${member.workflowStatus === "open" ? "Pause" : "Resume"} ${member.patientToken}`}
                            onClick={() => void toggle(member)}
                          >
                            {member.workflowStatus === "open" ? "Pause" : "Resume"}
                          </button>
                        )}{" "}
                        {canRemove &&
                          (confirming === member.id ? (
                            <span role="group" aria-label={`Confirm removing ${member.patientToken}`}>
                              <span className="muted">Remove? The agent will not call them again. </span>
                              <button
                                type="button"
                                className="btn btn-sm btn-danger"
                                disabled={pending}
                                onClick={() => void remove(member)}
                              >
                                Yes, remove
                              </button>{" "}
                              <button type="button" className="btn btn-sm" onClick={() => setConfirming(null)}>
                                Keep
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={pending}
                              aria-label={`Remove ${member.patientToken}`}
                              onClick={() => setConfirming(member.id)}
                            >
                              Remove
                            </button>
                          ))}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Tabs>
    </section>
  );
}
