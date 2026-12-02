import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type {
  AppSettings,
  CallPlanPreviewInput,
  Campaign,
  CampaignInput,
  CampaignOptions,
  EligiblePatient,
} from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { useAction } from "../../hooks/useAction";
import { useAsync, type AsyncState } from "../../hooks/useAsync";
import { formatDate, reasonLabel } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { AgentCallPlan } from "./AgentCallPlan";
import {
  localToday,
  toCampaignInput,
  validateCampaign,
  valuesFromCampaign,
  valuesFromDefaults,
  type CampaignFormErrors,
  type CampaignFormValues,
} from "./campaignValidation";

export const NO_PATIENT_SELECTED = "Select at least one eligible patient before creating the campaign.";

/** Create a campaign, or edit a draft one (the backend allows edits only in draft). */
export function CampaignFormPage() {
  const api = useApi();
  const { campaignId } = useParams();
  const load = useCallback(async () => {
    // A draft being edited keeps its own values; only a new campaign starts from Settings.
    const [options, campaign, defaults] = await Promise.all([
      api.getCampaignOptions(),
      campaignId ? api.getCampaign(campaignId) : Promise.resolve(null),
      campaignId ? Promise.resolve(null) : api.getCampaignDefaults(),
    ]);
    return { options, campaign, defaults };
  }, [api, campaignId]);
  const { state, reload } = useAsync(load);

  return (
    <>
      <PageHeader
        title={campaignId ? "Edit campaign" : "New campaign"}
        description="Name the campaign, choose the care gap and the dates, and check who will be called."
      />
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading campaign">
        {({ options, campaign, defaults }) =>
          campaign && campaign.status !== "draft" ? (
            <Banner variant="warning">
              Only a draft campaign can be edited. <Link to={`/campaigns/${campaign.id}`}>Back to the campaign</Link>
            </Banner>
          ) : (
            <CampaignForm options={options} campaign={campaign} defaults={defaults} />
          )
        }
      </AsyncView>
    </>
  );
}

/**
 * As soon as both dates and a care gap are set: the free appointment slots in that period at the
 * clinic that offers the visit (an eye exam needs the eye clinic), minus what running campaigns
 * already need, compared with the eligible patients below. Same count as the campaign page.
 */
/**
 * What the agent call plan needs from the form, or null until the dates, calling window and
 * numbers are valid and at least one patient is ticked.
 */
function callPlanPreview(
  values: CampaignFormValues,
  patients: number,
  campaignId: string | undefined,
): CallPlanPreviewInput | null {
  const dailyCallLimit = Number(values.dailyCallLimit);
  const maxAttempts = Number(values.maxAttempts);
  if (!values.startDate || !values.endDate || values.startDate > values.endDate) return null;
  if (!values.callingWindowStart || !values.callingWindowEnd) return null;
  if (values.callingWindowStart >= values.callingWindowEnd) return null;
  if (!Number.isInteger(dailyCallLimit) || dailyCallLimit < 1) return null;
  if (!Number.isInteger(maxAttempts) || maxAttempts < 1) return null;
  if (patients < 1) return null;
  return {
    startDate: values.startDate,
    endDate: values.endDate,
    callingWindowStart: values.callingWindowStart,
    callingWindowEnd: values.callingWindowEnd,
    dailyCallLimit,
    maxAttempts,
    patients,
    campaignId,
  };
}

/** The free appointment slots for the care gap in the dates (null until both are chosen). */
function useSlotAvailability(startDate: string, endDate: string, careGapCodes: string[]) {
  const api = useApi();
  const datesSet = Boolean(startDate && endDate && startDate <= endDate);
  const ready = datesSet && careGapCodes.length > 0;
  const codes = [...careGapCodes].sort().join(",");
  const load = useCallback(
    () => (ready ? api.countFreeSlots(startDate, endDate, codes.split(",")) : Promise.resolve(null)),
    [api, ready, startDate, endDate, codes],
  );
  return { datesSet, ready, state: useAsync(load).state };
}

/**
 * How many of the ticked patients the campaign will really call: as when it is saved, only the
 * first ones up to the free appointment slots. Undefined while that is not known yet.
 */
function patientsTaken(
  ticked: number,
  slots: ReturnType<typeof useSlotAvailability>,
): number | undefined {
  if (!slots.ready || slots.state.status === "error") return ticked;
  if (slots.state.status !== "success" || !slots.state.data) return undefined;
  return Math.min(ticked, slots.state.data.available);
}

function SlotPreview({
  startDate,
  endDate,
  eligibleCount,
  slots,
}: {
  startDate: string;
  endDate: string;
  /** Patients selected for the campaign; undefined while the list loads. */
  eligibleCount: number | undefined;
  slots: ReturnType<typeof useSlotAvailability>;
}) {
  const { datesSet, ready, state } = slots;

  let body;
  if (!datesSet) {
    body = <p className="muted">Choose a start and end date to see the free appointment slots.</p>;
  } else if (!ready) {
    body = <p className="muted">Choose the care gap to see the free slots at the clinic that offers it.</p>;
  } else if (state.status === "loading") {
    body = (
      <p className="muted" role="status">
        Checking free slots…
      </p>
    );
  } else if (state.status === "error" || !state.data) {
    body = <p className="field-error">Could not check free slots.</p>;
  } else {
    const { freeSlots, neededByOtherCampaigns, available } = state.data;
    const short = eligibleCount === undefined ? 0 : Math.max(0, eligibleCount - available);
    body = (
      <>
        <p>
          <strong>{freeSlots}</strong> free appointment {freeSlots === 1 ? "slot" : "slots"} at the clinic for this care
          gap, {formatDate(startDate)} – {formatDate(endDate)}.
          {neededByOtherCampaigns > 0 && (
            <>
              {" "}
              Running campaigns already need <strong>{neededByOtherCampaigns}</strong> of them, so{" "}
              <strong>{available}</strong> {available === 1 ? "is" : "are"} left for this campaign.
            </>
          )}
        </p>
        {eligibleCount !== undefined &&
          eligibleCount > 0 &&
          (short === 0 ? (
            <p className="slot-enough">
              Enough for all <strong>{eligibleCount}</strong> selected {eligibleCount === 1 ? "patient" : "patients"}.
            </p>
          ) : (
            <p className="slot-short">
              <strong>{eligibleCount}</strong> selected patients, <strong>{available}</strong>{" "}
              {available === 1 ? "slot" : "slots"}:{" "}
              {available === 0 ? (
                <>no patient can be added. Choose other dates, or ask an Admin to add slots.</>
              ) : (
                <>
                  only the first <strong>{available}</strong> will be added and the other <strong>{short}</strong> will
                  not. Untick the patients you do not want first, choose longer dates, or ask an Admin to add slots.
                </>
              )}
            </p>
          ))}
      </>
    );
  }
  return (
    <section className="card slot-preview" aria-label="Schedule availability" aria-live="polite">
      <h2>Schedule availability</h2>
      {body}
    </section>
  );
}


/**
 * The patients this campaign could call for the chosen care gap, before anything is saved: one
 * checkbox each and Select All, with a search box. Saving calls exactly the ticked patients (the
 * server checks each again). Patients already enrolled in another active campaign for this care
 * gap are shown but cannot be ticked.
 */
function EligiblePatients({
  careGapCode,
  state,
  selected,
  onChange,
  error,
}: {
  careGapCode: string | undefined;
  /** Loaded once by the form and shared with the slot check. */
  state: AsyncState<EligiblePatient[] | null>;
  selected: ReadonlySet<string>;
  onChange: (next: Set<string>) => void;
  error?: string;
}) {
  const [search, setSearch] = useState("");
  const isAdmin = can(useCurrentUser().role, "approveCampaigns");

  let body;
  if (!careGapCode) {
    body = <p className="muted">Choose the care gap to see the patients this campaign can call.</p>;
  } else if (state.status === "loading") {
    body = (
      <p className="muted" role="status">
        Finding eligible patients…
      </p>
    );
  } else if (state.status === "error") {
    body = <p className="field-error">Could not load the eligible patients.</p>;
  } else {
    const rows: EligiblePatient[] = state.data ?? [];
    const eligible = rows.filter((row) => row.eligible);
    const excluded = rows.filter((row) => !row.eligible);
    const term = search.trim().toLowerCase();
    const shown = term
      ? eligible.filter((row) => row.patientToken.toLowerCase().includes(term) || row.fullName.toLowerCase().includes(term))
      : eligible;
    // Select All works on what the search shows, and never on patients who cannot be ticked.
    const tickable = shown.filter((row) => row.selectable);
    const allShownTicked = tickable.length > 0 && tickable.every((row) => selected.has(row.patientToken));
    const someShownTicked = tickable.some((row) => selected.has(row.patientToken));

    function toggle(patientToken: string, on: boolean) {
      const next = new Set(selected);
      if (on) next.add(patientToken);
      else next.delete(patientToken);
      onChange(next);
    }

    function toggleAll(on: boolean) {
      const next = new Set(selected);
      for (const row of tickable) {
        if (on) next.add(row.patientToken);
        else next.delete(row.patientToken);
      }
      onChange(next);
    }

    body = (
      <>
        <p>
          <strong>{selected.size}</strong> of {eligible.length} eligible {eligible.length === 1 ? "patient" : "patients"}{" "}
          selected.
          {!isAdmin && <span className="muted"> Your selection is a proposal: the Admin can change it before approving.</span>}
          {excluded.length > 0 && (
            <span className="muted">
              {" "}
              {excluded.length} excluded ({summarizeReasons(excluded)}).
            </span>
          )}
        </p>
        {eligible.length === 0 ? (
          <Banner variant="warning">Nobody is eligible for this care gap, so this campaign cannot be created.</Banner>
        ) : (
          <>
            <FormField label="Search patients">
              {(props) => (
                <input
                  {...props}
                  type="search"
                  placeholder="MRN or name"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              )}
            </FormField>
            <div className="table-scroll eligible-list">
              <table>
                <caption className="sr-only">Eligible patients</caption>
                <thead>
                  <tr>
                    <th scope="col" className="check-cell">
                      <IndeterminateCheckbox
                        checked={allShownTicked}
                        indeterminate={someShownTicked && !allShownTicked}
                        disabled={tickable.length === 0}
                        label="Select All"
                        onChange={toggleAll}
                      />
                    </th>
                    <th scope="col">MRN</th>
                    <th scope="col">Full name</th>
                    <th scope="col">Hospital</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((row) => (
                    <tr key={row.patientToken} className={row.selectable ? undefined : "row-disabled"}>
                      <td className="check-cell">
                        <input
                          type="checkbox"
                          aria-label={`Select ${row.patientToken} ${row.fullName}`}
                          checked={selected.has(row.patientToken)}
                          disabled={!row.selectable}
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
                  ))}
                </tbody>
              </table>
            </div>
            {shown.length === 0 && <p className="muted">No eligible patient matches “{search.trim()}”.</p>}
          </>
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </>
    );
  }
  return (
    <section className="form-section" aria-label="Eligible patients" aria-live="polite">
      <h2 className="form-section-title">
        <span className="step-badge" aria-hidden="true">4</span>
        Eligible patients
      </h2>
      {body}
    </section>
  );
}

/** A labelled checkbox that can show "some selected" (the Select All box). */
export function IndeterminateCheckbox({
  checked,
  indeterminate,
  disabled,
  label,
  onChange,
}: {
  checked: boolean;
  indeterminate: boolean;
  disabled?: boolean;
  label: string;
  onChange: (checked: boolean) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = indeterminate;
  }, [indeterminate]);
  return (
    <label className="check-all">
      <input
        ref={ref}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />{" "}
      {label}
    </label>
  );
}

/** "contact_preference_mail" ×3, "existing_appointment" ×1 → "Prefers mail: 3, Existing appointment: 1". */
function summarizeReasons(rows: EligiblePatient[]): string {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const key = row.exclusionReason ?? "other";
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return [...counts].map(([reason, count]) => `${reasonLabel(reason)}: ${count}`).join(", ");
}

interface CampaignFormProps {
  options: CampaignOptions;
  campaign: Campaign | null;
  defaults: AppSettings | null;
}

function CampaignForm({ options, campaign, defaults }: CampaignFormProps) {
  const api = useApi();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const { pending, error, run } = useAction();
  const [values, setValues] = useState<CampaignFormValues>(() => {
    if (campaign) return valuesFromCampaign(campaign);
    if (defaults) return valuesFromDefaults(defaults);
    throw new Error("A new campaign needs the Settings defaults");
  });
  const [errors, setErrors] = useState<CampaignFormErrors & { patients?: string }>({});
  // An Admin can create and start a campaign in one go; others create a draft for an Admin.
  const canStart = !campaign && can(user.role, "approveCampaigns");
  // Who the chosen care gap could call: listed below with a checkbox each.
  const careGapCode = values.careGapCodes[0];
  const loadEligible = useCallback(
    () => (careGapCode ? api.previewEligiblePatients(careGapCode, campaign?.id) : Promise.resolve(null)),
    [api, careGapCode, campaign?.id],
  );
  const eligible = useAsync(loadEligible).state;
  // The ticked patients (MRNs). Until someone ticks or unticks a box, a draft being edited shows
  // the patients it already calls; otherwise (a new campaign, or a new care gap) every patient
  // who can be ticked is ticked, and the user unticks the ones not to call.
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const slots = useSlotAvailability(values.startDate, values.endDate, values.careGapCodes);
  const [gapChanged, setGapChanged] = useState(false);
  const selected = useMemo(() => {
    if (picked) return picked;
    const rows = eligible.status === "success" && eligible.data ? eligible.data : [];
    const members = campaign && !gapChanged ? rows.filter((row) => row.isMember) : [];
    const ticked = members.length > 0 ? members : rows.filter((row) => row.eligible && row.selectable);
    return new Set(ticked.map((row) => row.patientToken));
  }, [picked, eligible, campaign, gapChanged]);
  const taken = patientsTaken(selected.size, slots);

  function changeSelection(next: Set<string>) {
    setPicked(next);
    if (next.size > 0) setErrors((current) => ({ ...current, patients: undefined }));
  }

  function update(field: Exclude<keyof CampaignFormValues, "careGapCodes">, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
  }

  /** One care gap per campaign: choosing one replaces the previous choice, and its eligible
   * patients start out all ticked. */
  function chooseGap(code: string) {
    setValues((current) => ({ ...current, careGapCodes: code ? [code] : [] }));
    setGapChanged(true);
    setPicked(null);
  }

  /** The ticked patients in the order of the list: when there are fewer free slots than ticked
   * patients, the server takes them from the top. */
  function selectedInListOrder(): string[] {
    const rows = eligible.status === "success" && eligible.data ? eligible.data : [];
    const inList = rows.map((row) => row.patientToken).filter((token) => selected.has(token));
    const listed = new Set(inList);
    return [...inList, ...[...selected].filter((token) => !listed.has(token))];
  }

  function validInput(): CampaignInput | null {
    const found: CampaignFormErrors & { patients?: string } = validateCampaign(values, {
      today: localToday(),
      savedStartDate: campaign?.startDate,
    });
    // The server checks this too; here it saves a round trip.
    if (selected.size === 0) found.patients = NO_PATIENT_SELECTED;
    setErrors(found);
    return Object.keys(found).filter((key) => found[key as keyof typeof found]).length > 0
      ? null
      : { ...toCampaignInput(values), patientIds: selectedInListOrder() };
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const input = validInput();
    if (!input) return;
    const saved = await run(() => (campaign ? api.updateCampaign(campaign.id, input) : api.createCampaign(input)));
    if (saved) navigate(`/campaigns/${saved.campaign.id}`, { state: { rejected: saved.rejected } });
  }

  /** Admin: create the campaign and approve it at once (Draft → Running). */
  async function createAndStart() {
    const input = validInput();
    if (!input) return;
    const created = await run(() => api.createCampaign(input));
    if (!created) return;
    // If starting fails (for example nobody is eligible), the draft is kept and opened.
    await run(() => api.approveAndStartCampaign(created.campaign.id));
    navigate(`/campaigns/${created.campaign.id}`, { state: { rejected: created.rejected } });
  }

  return (
    <form className="card" onSubmit={handleSubmit} noValidate aria-label="Campaign">
      {error && <Banner variant="error">{error}</Banner>}
      <div className="form-section">
        <h2 className="form-section-title">
          <span className="step-badge" aria-hidden="true">1</span>
          Campaign name and description
        </h2>
        <FormField label="Campaign name" error={errors.name}>
          {(props) => (
            <input {...props} type="text" value={values.name} onChange={(event) => update("name", event.target.value)} />
          )}
        </FormField>
        <FormField label="Campaign description" hint="Optional: what this campaign is for." error={errors.description}>
          {(props) => (
            <textarea
              {...props}
              rows={2}
              value={values.description}
              onChange={(event) => update("description", event.target.value)}
            />
          )}
        </FormField>
      </div>

      <div className="form-section">
        <h2 className="form-section-title">
          <span className="step-badge" aria-hidden="true">2</span>
          Care gap to close
        </h2>
        <FormField
          label="Care gap to close"
          error={errors.careGapCodes}
          hint={
            campaign
              ? "One care gap per campaign. Changing it changes who is called."
              : "One care gap per campaign. For another care gap, create another campaign."
          }
        >
          {(props) => (
            <select {...props} value={values.careGapCodes[0] ?? ""} onChange={(event) => chooseGap(event.target.value)}>
              <option value="">Choose a care gap</option>
              {options.careGapTypes.map((type) => (
                <option key={type.code} value={type.code}>
                  {type.label}
                </option>
              ))}
            </select>
          )}
        </FormField>
      </div>

      <div className="form-section">
        <h2 className="form-section-title">
          <span className="step-badge" aria-hidden="true">3</span>
          Dates and calling rules
        </h2>
        <div className="form-grid">
          <FormField label="Start date" error={errors.startDate}>
            {(props) => (
              <input
                {...props}
                type="date"
                min={campaign ? undefined : localToday()}
                value={values.startDate}
                onChange={(e) => update("startDate", e.target.value)}
              />
            )}
          </FormField>
          <FormField label="End date" error={errors.endDate}>
            {(props) => (
              <input {...props} type="date" value={values.endDate} onChange={(e) => update("endDate", e.target.value)} />
            )}
          </FormField>
          <FormField label="Calling window start" error={errors.callingWindowStart}>
            {(props) => (
              <input
                {...props}
                type="time"
                value={values.callingWindowStart}
                onChange={(e) => update("callingWindowStart", e.target.value)}
              />
            )}
          </FormField>
          <FormField label="Calling window end" error={errors.callingWindowEnd}>
            {(props) => (
              <input
                {...props}
                type="time"
                value={values.callingWindowEnd}
                onChange={(e) => update("callingWindowEnd", e.target.value)}
              />
            )}
          </FormField>
          <FormField label="Maximum calls per patient" error={errors.maxAttempts}>
            {(props) => (
              <input {...props} type="number" value={values.maxAttempts} onChange={(e) => update("maxAttempts", e.target.value)} />
            )}
          </FormField>
        </div>
        <fieldset className="mode-choice">
          <legend>How the calls are made</legend>
          <label className="mode-option" aria-label="Normal">
            <input
              type="radio"
              name="mode"
              value="normal"
              checked={values.mode !== "automated"}
              onChange={() => update("mode", "normal")}
            />
            <span>
              <strong>Normal</strong>
              <span className="muted">
                The agent calls the patients at their planned times, and people can talk to them in Chat or Browser
                call.
              </span>
            </span>
          </label>
          <label className="mode-option" aria-label="Automated (simulation)">
            <input
              type="radio"
              name="mode"
              value="automated"
              checked={values.mode === "automated"}
              onChange={() => update("mode", "automated")}
            />
            <span>
              <strong>Automated (simulation)</strong>
              <span className="muted">
                Once it runs, at each planned time the agent talks on its own to a simulated patient played by an AI
                model. Each patient gets a scenario (books a visit, asks for a callback, doesn't answer, a clinical
                question, a barrier, asks for a person, …) that you can change on the campaign page.
              </span>
            </span>
          </label>
        </fieldset>
        <SlotPreview
          startDate={values.startDate}
          endDate={values.endDate}
          eligibleCount={eligible.status === "success" ? selected.size : undefined}
          slots={slots}
        />
      </div>
      <AgentCallPlan
        preview={taken === undefined ? null : callPlanPreview(values, taken, campaign?.id)}
        note={
          taken !== undefined && taken < selected.size
            ? `Planned for the ${taken} ${taken === 1 ? "patient" : "patients"} the free appointment slots allow, ` +
              `of the ${selected.size} ticked: only they are added when the campaign is saved.`
            : undefined
        }
      />

      <EligiblePatients
        careGapCode={careGapCode}
        state={eligible}
        selected={selected}
        onChange={changeSelection}
        error={errors.patients}
      />

      <div className="form-footer">
        {campaign ? (
          <button type="submit" className="btn btn-primary" disabled={pending}>
            {pending ? "Saving…" : "Save changes"}
          </button>
        ) : (
          <>
            <button type="submit" className={canStart ? "btn" : "btn btn-primary"} disabled={pending}>
              Create draft
            </button>
            {canStart && (
              <button type="button" className="btn btn-primary" disabled={pending} onClick={() => void createAndStart()}>
                Start campaign
              </button>
            )}
            {pending && <span className="muted">Saving…</span>}
          </>
        )}
        <Link to={campaign ? `/campaigns/${campaign.id}` : "/campaigns"}>Cancel</Link>
      </div>
      {!campaign && (
        <p className="muted form-note">
          {canStart
            ? "Create draft saves it for later; Start campaign saves and starts it now (calls begin on the start date, inside the calling window)."
            : "Create draft saves it for an Admin, who approves (starts) it or rejects it with a reason."}
        </p>
      )}
    </form>
  );
}
