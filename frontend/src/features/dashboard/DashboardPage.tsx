import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type { DashboardData, DashboardFilters } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { Icon, type IconName } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import { saveFile } from "../../lib/download";
import { formatDate, formatPercent } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";

// Filters live in the address (?campaign=&from=&to=) so a view can be shared. There is no language
// filter: the agent and every patient are English only.
const PARAM = { campaignId: "campaign", dateFrom: "from", dateTo: "to" } as const;
type FilterKey = keyof typeof PARAM;

export function DashboardPage() {
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const filters: DashboardFilters = {
    campaignId: params.get(PARAM.campaignId) || undefined,
    dateFrom: params.get(PARAM.dateFrom) || undefined,
    dateTo: params.get(PARAM.dateTo) || undefined,
  };
  const { campaignId, dateFrom, dateTo } = filters;
  const rangeError = dateFrom && dateTo && dateFrom > dateTo ? "The start date must be on or before the end date." : undefined;

  const loadCampaigns = useCallback(() => api.listCampaigns(), [api]);
  const campaigns = useAsync(loadCampaigns).state;
  const load = useCallback(
    () => api.getDashboard({ campaignId, dateFrom, dateTo }),
    [api, campaignId, dateFrom, dateTo],
  );
  const { state, reload } = useAsync(load);
  const download = useAction();

  function setFilter(key: FilterKey, value: string) {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value) next.set(PARAM[key], value);
      else next.delete(PARAM[key]);
      return next;
    });
  }

  async function exportCsv() {
    const file = await download.run(() => api.exportCallsCsv({ campaignId, dateFrom, dateTo }));
    if (file) saveFile(file);
  }

  const filtered = Boolean(campaignId || dateFrom || dateTo);

  const activeCount = [campaignId, dateFrom || dateTo].filter(Boolean).length;
  const campaignName =
    campaignId && campaigns.status === "success"
      ? (campaigns.data.find((campaign) => campaign.id === campaignId)?.name ?? "One campaign")
      : "All campaigns";
  const dates =
    dateFrom || dateTo
      ? `${dateFrom ? formatDate(dateFrom) : "the start"} – ${dateTo ? formatDate(dateTo) : "today"}`
      : "All dates";

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Calls, verified patients, appointments and the open worklist."
        actions={
          // Every filter in one dropdown, with the CSV download beside it, on the right.
          <div className="dashboard-actions">
            <FiltersMenu activeCount={activeCount}>
              <form className="filters-form" aria-label="Dashboard filters" onSubmit={(event) => event.preventDefault()}>
                <FormField label="Campaign">
                  {(props) => (
                    <select {...props} value={campaignId ?? ""} onChange={(e) => setFilter("campaignId", e.target.value)}>
                      <option value="">All campaigns</option>
                      {campaigns.status === "success" &&
                        campaigns.data.map((campaign) => (
                          <option key={campaign.id} value={campaign.id}>
                            {campaign.name}
                          </option>
                        ))}
                    </select>
                  )}
                </FormField>
                <div className="filters-dates">
                  <FormField label="From">
                    {(props) => (
                      <input {...props} type="date" value={dateFrom ?? ""} max={dateTo} onChange={(e) => setFilter("dateFrom", e.target.value)} />
                    )}
                  </FormField>
                  <FormField label="To" error={rangeError}>
                    {(props) => (
                      <input {...props} type="date" value={dateTo ?? ""} min={dateFrom} onChange={(e) => setFilter("dateTo", e.target.value)} />
                    )}
                  </FormField>
                </div>
                {filtered && (
                  <button type="button" className="btn" onClick={() => setParams({})}>
                    Clear filters
                  </button>
                )}
              </form>
            </FiltersMenu>
            <button type="button" className="btn" disabled={download.pending || Boolean(rangeError)} onClick={() => void exportCsv()}>
              {download.pending ? <span className="spinner" aria-hidden="true" /> : <Icon name="download" size={16} />}
              {download.pending ? "Preparing…" : "Download calls (CSV)"}
            </button>
          </div>
        }
      />
      {/* The filters are tucked into the dropdown, so what they are set to is always spelled out. */}
      <p className="dashboard-showing" aria-label="Showing">
        Showing <strong>{campaignName}</strong> · <strong>{dates}</strong>
      </p>
      {download.error && <Banner variant="error">{download.error}</Banner>}
      <p className="muted dashboard-note">
        <Icon name="info" size={15} />
        Dates filter calls (by dial time) and appointments (by visit time), in UTC. Open worklist shows the current state.
      </p>
      {rangeError ? (
        <Banner variant="warning">{rangeError}</Banner>
      ) : (
        <AsyncView state={state} onRetry={reload} loadingLabel="Loading dashboard">
          {(data) => <DashboardContent data={data} campaignId={campaignId} dated={Boolean(dateFrom || dateTo)} />}
        </AsyncView>
      )}
    </>
  );
}

/** A "Filters" button on the right that opens every dashboard filter in one dropdown panel. */
function FiltersMenu({ activeCount, children }: { activeCount: number; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return undefined;
    function onPointerDown(event: PointerEvent) {
      if (boxRef.current && !boxRef.current.contains(event.target as Node)) setOpen(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div className="filters-menu" ref={boxRef}>
      <button
        ref={buttonRef}
        type="button"
        className="btn"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
      >
        <Icon name="search" size={16} />
        Filters{activeCount > 0 && <span className="filters-count">{activeCount}</span>}
        <Icon name="chevronRight" size={14} className={`icon filters-chevron${open ? " filters-chevron-open" : ""}`} />
      </button>
      {open && (
        <div id={panelId} className="filters-panel">
          {children}
          <div className="filters-done">
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setOpen(false)}>
              Done
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

type KpiTone = "blue" | "teal" | "emerald" | "indigo" | "amber";

interface KpiProps {
  label: string;
  value: string | number;
  hint?: string;
  /** Where the number comes from: the screen with the details behind it. */
  link?: { to: string; text: string };
  /** Visual only: the card's icon and accent colour. */
  icon: IconName;
  tone: KpiTone;
  /** Visual only: a 0–1 fraction drawn as a bar under the number (its value is already in the hint). */
  meter?: number;
}

function Kpi({ label, value, hint, link, icon, tone, meter }: KpiProps) {
  return (
    <section className={`card kpi kpi-${tone}`} aria-label={label}>
      <div className="kpi-top">
        <h2>{label}</h2>
        <span className="kpi-icon" aria-hidden="true">
          <Icon name={icon} size={18} />
        </span>
      </div>
      <p className="kpi-value">{link ? <Link to={link.to}>{value}</Link> : value}</p>
      {hint && <p className="muted">{hint}</p>}
      {meter !== undefined && (
        <span className="meter" aria-hidden="true">
          <span style={{ width: `${Math.min(100, Math.max(0, meter * 100))}%` }} />
        </span>
      )}
      {link && (
        <Link className="kpi-link" to={link.to}>
          {link.text} →
        </Link>
      )}
    </section>
  );
}

/**
 * The average calls per day: the calls in the period divided by the number of calendar days in it
 * (days without calls count too). The period is the From–To dates when set, otherwise the last
 * 14 days. The screen says this in words, not as a formula.
 */
function averagePerDay(trend: DashboardData["trend"]): { average: number; from?: string; to?: string } {
  const calls = trend.reduce((sum, point) => sum + point.calls, 0);
  const days = trend.length;
  return { average: days ? calls / days : 0, from: trend[0]?.date, to: trend[days - 1]?.date };
}

/**
 * Kept short on purpose: five key numbers. Each number links to the screen with the details, so
 * the dashboard is where the work starts.
 */
function DashboardContent({ data, campaignId, dated }: { data: DashboardData; campaignId?: string; dated: boolean }) {
  const { kpis } = data;
  const perDay = averagePerDay(data.trend);
  const period = perDay.from && perDay.to ? `${formatDate(perDay.from)} – ${formatDate(perDay.to)}` : "";
  const user = useCurrentUser();
  const conversations = can(user.role, "viewConversations")
    ? { to: campaignId ? `/conversations?campaign=${encodeURIComponent(campaignId)}` : "/conversations", text: "View conversations" }
    : undefined;
  const appointments = can(user.role, "viewAppointments") ? { to: "/appointments", text: "View appointments" } : undefined;
  const worklist = can(user.role, "viewWorklist") ? { to: "/worklist", text: "Open the worklist" } : undefined;
  return (
    <>
      <div className="kpi-grid">
        {/* Each box: a plain name, then one sentence saying what the number counts. */}
        <Kpi
          label="Calls made"
          value={kpis.callsMade}
          hint={`Calls the voice agent made to patients. ${formatPercent(kpis.connectRate)} of them were answered.`}
          link={conversations}
          icon="phone"
          tone="blue"
          meter={kpis.connectRate}
        />
        <Kpi
          label="Average calls per day"
          value={perDay.average.toFixed(1)}
          hint={`How many calls the agent made on a typical day ${
            dated ? "in the dates you chose" : "over the last 14 days"
          } (${period}), quiet days included.`}
          icon="activity"
          tone="indigo"
        />
        <Kpi
          label="Identity verified"
          value={kpis.verified}
          hint="Calls where the patient confirmed who they are before anything private was discussed."
          link={conversations}
          icon="verified"
          tone="teal"
        />
        <Kpi
          label="Appointments booked"
          value={kpis.appointments}
          hint="Visits booked for patients, by the voice agent during a call or by staff."
          link={appointments}
          icon="appointments"
          tone="emerald"
        />
        <Kpi
          label="Worklist items waiting"
          value={kpis.openWorklist}
          hint="Callbacks, escalations and follow-ups that still need a person."
          link={worklist}
          icon="worklist"
          tone="amber"
        />
      </div>
    </>
  );
}
