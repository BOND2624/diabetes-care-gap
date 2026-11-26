import { useCallback, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import { AsyncView } from "../../components/AsyncView";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { Pagination } from "../../components/Pagination";
import { StatusBadge } from "../../components/StatusBadge";
import { useAsync } from "../../hooks/useAsync";
import { formatDateTime } from "../../lib/format";

export function ConversationsPage() {
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const campaignId = params.get("campaign") ?? "";
  const [page, setPage] = useState(1);
  const loadCampaigns = useCallback(() => api.listCampaigns(), [api]);
  const campaigns = useAsync(loadCampaigns).state;
  const load = useCallback(
    () => api.listConversations({ campaignId: campaignId || undefined, page }),
    [api, campaignId, page],
  );
  const { state, reload } = useAsync(load);

  function chooseCampaign(value: string) {
    setPage(1);
    setParams(value ? { campaign: value } : {});
  }

  return (
    <>
      <PageHeader title="Conversations" description="Every connected call: transcript, findings and AI performance." />
      <div className="card filter-bar">
        <FormField label="Campaign">
          {(props) => (
            <select {...props} value={campaignId} onChange={(e) => chooseCampaign(e.target.value)}>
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
      </div>
      <AsyncView
        state={state}
        onRetry={reload}
        loadingLabel="Loading conversations"
        isEmpty={(result) => result.items.length === 0}
        emptyTitle="No conversations"
        emptyMessage="No connected calls yet for this selection."
      >
        {(result) => (
          <>
            <div className="table-wrap">
              <table>
                <caption className="sr-only">Conversations</caption>
                <thead>
                  <tr>
                    <th scope="col">Patient name</th>
                    <th scope="col">MRN</th>
                    <th scope="col">Campaign</th>
                    <th scope="col">Conversation status</th>
                    <th scope="col">Started</th>
                    <th scope="col">Next action</th>
                  </tr>
                </thead>
                <tbody>
                  {result.items.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <Link to={`/conversations/${row.id}`}>{row.patientName || row.patientToken}</Link>
                      </td>
                      <td>
                        <Link className="mono" to={`/patients/${row.patientToken}`}>
                          {row.patientToken}
                        </Link>
                      </td>
                      <td>
                        {row.campaignName}
                        {row.channel === "chat" && <span className="badge badge-draft">Chat</span>}
                      </td>
                      <td>{row.outcome ? <StatusBadge value={row.outcome} /> : <StatusBadge value="in_progress" />}</td>
                      <td>{formatDateTime(row.startedAt)}</td>
                      <td>{row.nextAction}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="table-footer">
              <p className="muted result-count">{result.total} conversations</p>
              <Pagination page={result.page} pageSize={result.pageSize} totalItems={result.total} onPageChange={setPage} />
            </div>
          </>
        )}
      </AsyncView>
    </>
  );
}
