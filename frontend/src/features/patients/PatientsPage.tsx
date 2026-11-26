import { useCallback, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import { AsyncView } from "../../components/AsyncView";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { Pagination } from "../../components/Pagination";
import { useAsync } from "../../hooks/useAsync";

export function PatientsPage() {
  const api = useApi();
  const [draft, setDraft] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const load = useCallback(() => api.listPatients({ search, page }), [api, search, page]);
  const { state, reload } = useAsync(load);

  function handleSearch(event: FormEvent) {
    event.preventDefault();
    setPage(1);
    setSearch(draft.trim());
  }

  return (
    <>
      <PageHeader title="Patients" description="Synthetic patients in the diabetes program, with their care gaps and calls." />
      <form className="card filter-bar filter-bar-search" onSubmit={handleSearch} aria-label="Patient search" noValidate>
        <FormField label="MRN">
          {(props) => (
            <input
              {...props}
              type="search"
              placeholder="e.g. MRN-001"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
            />
          )}
        </FormField>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary">
            <Icon name="search" size={16} />
            Search
          </button>
        </div>
      </form>
      <AsyncView
        state={state}
        onRetry={reload}
        loadingLabel="Loading patients"
        isEmpty={(result) => result.items.length === 0}
        emptyTitle="No patients"
        emptyMessage="No patient has this MRN. Check the number, e.g. MRN-001."
      >
        {(result) => (
          <>
            <div className="table-wrap">
              <table>
                <caption className="sr-only">Patients</caption>
                <thead>
                  <tr>
                    <th scope="col">MRN</th>
                    <th scope="col">Full name</th>
                    <th scope="col">Hospital</th>
                  </tr>
                </thead>
                <tbody>
                  {result.items.map((patient) => (
                    <tr key={patient.id}>
                      <td>
                        <Link className="mono" to={`/patients/${patient.id}`}>
                          {patient.id}
                        </Link>
                      </td>
                      <td>{patient.fullName}</td>
                      <td>{patient.hospital || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="table-footer">
              <p className="muted result-count">{result.total} patients</p>
              <Pagination page={result.page} pageSize={result.pageSize} totalItems={result.total} onPageChange={setPage} />
            </div>
          </>
        )}
      </AsyncView>
    </>
  );
}
