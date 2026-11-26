import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import { WORKLIST_TYPES, type Assignee, type WorklistItem } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { Tabs } from "../../components/Tabs";
import { useAsync } from "../../hooks/useAsync";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { WorklistCard } from "./WorklistCard";

const TAB_LABELS = { callback: "Callbacks", escalation: "Escalations", follow_up: "Follow-ups" } as const;

/** Whose items to show. Each option is worded so it explains itself. */
const WHOSE = {
  all: "Everyone's items",
  mine: "Only items assigned to me",
  unassigned: "Items not assigned to anyone yet",
} as const;
type Whose = keyof typeof WHOSE;

/** Which items by progress. "Done" is what used to be called resolved. */
const PROGRESS = {
  open: "Still to do",
  done: "Done (resolved)",
  all: "Both: still to do and done",
} as const;
type Progress = keyof typeof PROGRESS;

function matches(item: WorklistItem, whose: Whose, progress: Progress, userId: string): boolean {
  const done = item.status === "resolved";
  if (progress === "open" && done) return false;
  if (progress === "done" && !done) return false;
  if (whose === "mine") return item.assignedToId === userId;
  if (whose === "unassigned") return !item.assignedToId;
  return true;
}

export function WorklistPage() {
  const api = useApi();
  const user = useCurrentUser();
  // ?item=<id> (e.g. from the chat's "Open Worklist Item"): open that item's tab and show it.
  const [params] = useSearchParams();
  const focusId = params.get("item");
  const [chosenTab, setTab] = useState<string | null>(null);
  const [whose, setWhose] = useState<Whose>("all");
  const [progress, setProgress] = useState<Progress>(focusId ? "all" : "open");
  const [notice, setNotice] = useState<string | null>(null);
  const load = useCallback(() => api.listWorklist({}), [api]);
  const { state, reload, refresh } = useAsync(load);
  // Coordinators and the Admin reassign items: they get the list of people to choose from.
  const assigns = can(user.role, "actOnWorklist");
  const loadAssignees = useCallback(
    () => (assigns ? api.listWorklistAssignees() : Promise.resolve([] as Assignee[])),
    [api, assigns],
  );
  const assignees = useAsync(loadAssignees).state;
  const loadAlerts = useCallback(
    () => (assigns ? api.getWorklistAlerts() : Promise.resolve({ unassigned: 0, message: null })),
    [api, assigns],
  );
  const alerts = useAsync(loadAlerts);
  const works = can(user.role, "workWorklist");
  const focused = state.status === "success" && focusId ? state.data.find((item) => item.id === focusId) : undefined;
  // A linked item opens on its own tab until the person picks another one.
  const tab = chosenTab ?? focused?.type ?? "escalation";

  useEffect(() => {
    if (focused) document.getElementById(`item-${focused.id}`)?.scrollIntoView?.({ block: "center" });
  }, [focused]);

  function changed(message: string) {
    setNotice(message);
    refresh();
    alerts.refresh();
  }

  return (
    <>
      <PageHeader
        title="Worklist"
        description="Callbacks, escalations and follow-ups that need a person. The system assigns each one by its concern (no claiming); the person it is assigned to starts it and marks it resolved with a note."
        actions={
          <form className="worklist-filters" aria-label="Worklist filters" onSubmit={(event) => event.preventDefault()}>
            <FormField label="Whose items">
              {(props) => (
                <select {...props} value={whose} onChange={(event) => setWhose(event.target.value as Whose)}>
                  {(Object.keys(WHOSE) as Whose[])
                    .filter((key) => key !== "mine" || works)
                    .map((key) => (
                      <option key={key} value={key}>
                        {WHOSE[key]}
                      </option>
                    ))}
                </select>
              )}
            </FormField>
            <FormField label="Progress">
              {(props) => (
                <select {...props} value={progress} onChange={(event) => setProgress(event.target.value as Progress)}>
                  {(Object.keys(PROGRESS) as Progress[]).map((key) => (
                    <option key={key} value={key}>
                      {PROGRESS[key]}
                    </option>
                  ))}
                </select>
              )}
            </FormField>
          </form>
        }
      />
      <p className="dashboard-showing" aria-label="Showing">
        Showing <strong>{WHOSE[whose].toLowerCase()}</strong> · <strong>{PROGRESS[progress].toLowerCase()}</strong>
      </p>
      {!works && <Banner variant="info">You can view the worklist. Staff and Staff Coordinators work these items.</Banner>}
      {alerts.state.status === "success" && alerts.state.data.message && (
        <Banner variant="warning">
          {alerts.state.data.message}{" "}
          <button type="button" className="btn btn-sm" onClick={() => setWhose("unassigned")}>
            Show the unassigned queue
          </button>
        </Banner>
      )}
      {focusId && state.status === "success" && !focused && (
        <Banner variant="info">That worklist item is not one you can open (it is assigned to someone else).</Banner>
      )}
      {notice && <Banner variant="success">{notice}</Banner>}
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading worklist">
        {(items) => {
          const visible = items.filter((item) => matches(item, whose, progress, user.id));
          const byType = (type: string) => visible.filter((item: WorklistItem) => item.type === type);
          const shown = byType(tab);
          return (
            <Tabs
              label="Worklist type"
              activeId={tab}
              onChange={setTab}
              tabs={WORKLIST_TYPES.map((type) => ({ id: type, label: TAB_LABELS[type], count: byType(type).length }))}
            >
              {shown.length === 0 ? (
                <p className="muted">
                  No {TAB_LABELS[tab as keyof typeof TAB_LABELS].toLowerCase()} here: {WHOSE[whose].toLowerCase()},{" "}
                  {PROGRESS[progress].toLowerCase()}.
                </p>
              ) : (
                shown.map((item) => (
                  <WorklistCard
                    key={item.id}
                    item={item}
                    assignees={assigns && assignees.status === "success" ? assignees.data : null}
                    onChanged={changed}
                    highlighted={item.id === focusId}
                  />
                ))
              )}
            </Tabs>
          );
        }}
      </AsyncView>
    </>
  );
}
