import { useCallback, useState, type FormEvent } from "react";
import { useApi } from "../../api/ApiContext";
import type { AuditFilters } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { useAsync } from "../../hooks/useAsync";
import { formatDateTime } from "../../lib/format";

const NO_FILTERS: AuditFilters = { userEmail: "", action: "", dateFrom: "", dateTo: "" };

export function AuditLogPage() {
  const api = useApi();
  // `draft` is what is typed in the form; `applied` is what the list was loaded with.
  const [draft, setDraft] = useState<AuditFilters>(NO_FILTERS);
  const [applied, setApplied] = useState<AuditFilters>(NO_FILTERS);
  const [rangeError, setRangeError] = useState<string | null>(null);

  const load = useCallback(() => api.listAuditLog(applied), [api, applied]);
  const { state, reload } = useAsync(load);

  function update(field: keyof AuditFilters, value: string) {
    setDraft((current) => ({ ...current, [field]: value }));
  }

  function handleApply(event: FormEvent) {
    event.preventDefault();
    if (draft.dateFrom && draft.dateTo && draft.dateFrom > draft.dateTo) {
      setRangeError("The start date must be on or before the end date.");
      return;
    }
    setRangeError(null);
    setApplied(draft);
  }

  function handleReset() {
    setDraft(NO_FILTERS);
    setApplied(NO_FILTERS);
    setRangeError(null);
  }

  return (
    <>
      <PageHeader title="Audit log" description="Every sign-in, user change, campaign decision and settings change." />

      <form className="card filter-bar" onSubmit={handleApply} aria-label="Audit log filters" noValidate>
        <FormField label="User">
          {(props) => (
            <input {...props} type="text" value={draft.userEmail} onChange={(e) => update("userEmail", e.target.value)} />
          )}
        </FormField>
        <FormField label="Action">
          {(props) => (
            <input {...props} type="text" value={draft.action} onChange={(e) => update("action", e.target.value)} />
          )}
        </FormField>
        <FormField label="From date" error={rangeError ?? undefined}>
          {(props) => (
            <input {...props} type="date" value={draft.dateFrom} onChange={(e) => update("dateFrom", e.target.value)} />
          )}
        </FormField>
        <FormField label="To date">
          {(props) => (
            <input {...props} type="date" value={draft.dateTo} onChange={(e) => update("dateTo", e.target.value)} />
          )}
        </FormField>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary">
            Apply filters
          </button>
          <button type="button" className="btn" onClick={handleReset}>
            Reset
          </button>
        </div>
      </form>

      <AsyncView
        state={state}
        onRetry={reload}
        loadingLabel="Loading audit log"
        isEmpty={(entries) => entries.length === 0}
        emptyTitle="No entries"
        emptyMessage="No audit entries match these filters."
      >
        {(entries) => (
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Audit log entries</caption>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">User</th>
                  <th scope="col">Action</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <tr key={entry.id}>
                    <td className="nowrap">{formatDateTime(entry.at)}</td>
                    <td>{entry.userEmail}</td>
                    <td>
                      <span className="chip chip-mono">{entry.action}</span>
                    </td>
                    <td>{entry.details}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </AsyncView>
    </>
  );
}
