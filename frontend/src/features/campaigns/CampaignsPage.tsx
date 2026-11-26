import { useCallback } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import { AsyncView } from "../../components/AsyncView";
import { PageHeader } from "../../components/PageHeader";
import { StatusBadge } from "../../components/StatusBadge";
import { useAsync } from "../../hooks/useAsync";
import { formatDate } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { useCareGapLabels } from "./useCareGapLabels";

export function CampaignsPage() {
  const api = useApi();
  const user = useCurrentUser();
  const gapLabel = useCareGapLabels();
  const load = useCallback(() => api.listCampaigns(), [api]);
  const { state, reload } = useAsync(load);

  return (
    <>
      <PageHeader
        title="Campaigns"
        description="Plan, approve and run outreach campaigns."
        actions={
          can(user.role, "editCampaigns") && (
            <Link className="btn btn-primary" to="/campaigns/new">
              New campaign
            </Link>
          )
        }
      />
      <AsyncView
        state={state}
        onRetry={reload}
        loadingLabel="Loading campaigns"
        isEmpty={(campaigns) => campaigns.length === 0}
        emptyTitle="No campaigns"
        emptyMessage="No campaigns have been created yet."
      >
        {(campaigns) => (
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Campaigns</caption>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Care gap</th>
                  <th scope="col">Dates</th>
                  <th scope="col">Status</th>
                  <th scope="col">Created by</th>
                </tr>
              </thead>
              <tbody>
                {campaigns.map((campaign) => (
                  <tr key={campaign.id}>
                    <td>
                      <Link to={`/campaigns/${campaign.id}`}>{campaign.name}</Link>
                      {campaign.sendBackReason && <span className="badge badge-sent_back">Sent back</span>}
                    </td>
                    <td>{campaign.careGapCodes.map(gapLabel).join(", ")}</td>
                    <td>
                      {formatDate(campaign.startDate)} – {formatDate(campaign.endDate)}
                    </td>
                    <td>
                      <StatusBadge value={campaign.status} />
                    </td>
                    <td>{campaign.createdBy}</td>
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
