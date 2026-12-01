import { useCallback } from "react";
import { Link, useParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import { AsyncView } from "../../components/AsyncView";
import { PageHeader } from "../../components/PageHeader";
import { StatusBadge } from "../../components/StatusBadge";
import { useAsync } from "../../hooks/useAsync";
import { formatDateTime, humanize } from "../../lib/format";

export function ConversationDetailPage() {
  const api = useApi();
  const { conversationId = "" } = useParams();
  const load = useCallback(() => api.getConversation(conversationId), [api, conversationId]);
  const { state, reload } = useAsync(load);

  return (
    <AsyncView state={state} onRetry={reload} loadingLabel="Loading conversation">
      {(conversation) => (
        <>
          <PageHeader
            title={`Conversation with ${conversation.patientName || conversation.patientToken}`}
            description={`${conversation.campaignName} · ${formatDateTime(conversation.startedAt)}`}
            actions={conversation.outcome && <StatusBadge value={conversation.outcome} />}
          />
          <section className="card" aria-label="Conversation summary">
            <h2>Summary</h2>
            <dl className="details">
              <dt>Patient name</dt>
              <dd>{conversation.patientName || "—"}</dd>
              <dt>MRN</dt>
              <dd>
                <Link className="mono" to={`/patients/${conversation.patientToken}`}>
                  {conversation.patientToken}
                </Link>
              </dd>
              <dt>Identity verified</dt>
              <dd>
                <span className={`badge ${conversation.verified ? "badge-approved" : "badge-unreachable"}`}>
                  {conversation.verified ? "Yes" : "No"}
                </span>
              </dd>
              <dt>Summary</dt>
              <dd>{conversation.summary || "—"}</dd>
              <dt>Next action</dt>
              <dd>{conversation.nextAction || "—"}</dd>
              <dt>AI latency</dt>
              <dd>{conversation.aiLatencyMs === null ? "—" : `${conversation.aiLatencyMs} ms per turn`}</dd>
              <dt>Tokens (prompt / completion)</dt>
              <dd>
                {conversation.promptTokens ?? "—"} / {conversation.completionTokens ?? "—"}
                {conversation.promptTokens && conversation.cachedPromptTokens ? (
                  <span className="muted">
                    {" "}
                    ({conversation.cachedPromptTokens} prompt tokens from the cache,{" "}
                    {Math.round((conversation.cachedPromptTokens / conversation.promptTokens) * 100)}%)
                  </span>
                ) : null}
                {conversation.tokensEstimated && <span className="muted"> (estimated: test model, not measured)</span>}
              </dd>
              <dt>Safety check</dt>
              <dd>
                {conversation.safetyCheckPassed === null ? "Not scored" : conversation.safetyCheckPassed ? "Passed" : "Failed"}
              </dd>
            </dl>
          </section>

          <section className="card" aria-label="Findings">
            <h2>Findings</h2>
            {conversation.findings.length === 0 ? (
              <p className="muted">No findings recorded.</p>
            ) : (
              <div className="table-scroll">
                <table>
                  <caption className="sr-only">Findings</caption>
                  <thead>
                    <tr>
                      <th scope="col">Type</th>
                      <th scope="col">Finding</th>
                      <th scope="col">What the patient said</th>
                      <th scope="col">Next action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {conversation.findings.map((finding) => (
                      <tr key={finding.id}>
                        <td>{humanize(finding.category ?? "outcome")}</td>
                        <td>
                          {finding.label}
                          {finding.isPrimary && <span className="badge">Headline</span>}
                        </td>
                        <td>{finding.statedSummary ?? "—"}</td>
                        <td>{finding.nextAction ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card" aria-label="Transcript">
            <h2>Transcript</h2>
            <p className="muted">Patient lines are redacted before they are stored.</p>
            <ol className="timeline transcript">
              {conversation.turns.map((turn) => (
                <li key={turn.id}>
                  {turn.patientText && (
                    <p className="turn turn-patient">
                      <strong>Patient:</strong> {turn.patientText}
                      {turn.safetyFlag !== "none" && (
                        <span className="badge badge-escalated">Safety: {humanize(turn.safetyFlag)}</span>
                      )}
                    </p>
                  )}
                  {turn.agentText && (
                    <p className="turn turn-agent">
                      <strong>Agent:</strong> {turn.agentText}
                    </p>
                  )}
                </li>
              ))}
            </ol>
          </section>
        </>
      )}
    </AsyncView>
  );
}
