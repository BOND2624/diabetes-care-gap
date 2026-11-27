import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type { Assignee, WorklistItem } from "../../api/types";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { useAction } from "../../hooks/useAction";
import { formatDateTime, formatSlotStart, roleLabel, toLocalInputValue } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { BookAppointmentForm } from "../appointments/BookAppointmentForm";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";
import { canChatOnItem, chatLinkForItem } from "../chat/chatLinks";

interface WorklistCardProps {
  item: WorklistItem;
  /** People the item can be reassigned to; null when this user cannot assign (shown as text). */
  assignees: Assignee[] | null;
  onChanged: (message: string) => void;
  /** Opened from a link (e.g. the chat's "Open Worklist Item"): shown highlighted. */
  highlighted?: boolean;
}

const STATUS_LABEL: Record<string, string> = {
  unassigned: "Unassigned",
  assigned: "Assigned",
  in_progress: "In Progress",
  resolved: "Resolved",
  open: "Open",
};

export function WorklistCard({ item, assignees, onChanged, highlighted = false }: WorklistCardProps) {
  const api = useApi();
  const user = useCurrentUser();
  const { pending, error, run } = useAction();
  const [resolving, setResolving] = useState(false);
  const [booking, setBooking] = useState(false);
  const [notes, setNotes] = useState("");
  const [notesError, setNotesError] = useState<string | undefined>();
  const [callAgain, setCallAgain] = useState(false);
  const [callback, setCallback] = useState(item.callbackAt ? toLocalInputValue(item.callbackAt) : "");

  const open = item.status !== "resolved";
  const coordinates = can(user.role, "actOnWorklist");
  // The person it is assigned to works and resolves it; a coordinator or the Admin can too.
  const mine = item.assignedToId === user.id;
  const canResolve = can(user.role, "workWorklist") && open && (mine || coordinates);
  const canStart = canResolve && item.status === "assigned" && Boolean(item.assignedToId);
  // Start Chat: the person handling the item talks with its patient on the Chat page, without
  // looking the patient up there (the server checks who may).
  const canChat = canChatOnItem(user, item);
  const label = `${item.reason} for ${item.patientToken}`;
  const gapLabel = useCareGapLabels();

  async function act<T>(action: () => Promise<T>, message: string) {
    if ((await run(action)) !== undefined) onChanged(message);
  }

  async function handleResolve(event: FormEvent) {
    event.preventDefault();
    if (!notes.trim()) {
      setNotesError("Say what was done.");
      return;
    }
    setNotesError(undefined);
    await act(
      () => api.resolveWorklistItem(item.id, notes.trim(), callAgain),
      callAgain ? "Item resolved. The patient is back in the daily calls." : "Item resolved.",
    );
  }

  async function assign(userId: string) {
    const person = assignees?.find((candidate) => candidate.id === userId);
    await act(
      () => api.assignWorklistItem(item.id, userId || null),
      person ? `Assigned to ${person.name}.` : "Item unassigned.",
    );
  }

  async function saveCallback(event: FormEvent) {
    event.preventDefault();
    if (!callback) return;
    await act(() => api.setWorklistCallback(item.id, new Date(callback).toISOString()), "Callback time saved.");
  }

  return (
    <article
      id={`item-${item.id}`}
      className={`card work-card work-card-${item.status}${highlighted ? " work-card-highlight" : ""}`}
      aria-label={label}
      aria-current={highlighted ? "true" : undefined}
    >
      <div className="item-header">
        {/* No priority: the agent records what happened; people decide what comes first. */}
        <h2>{item.reason}</h2>
        <span className={`badge badge-${item.status}`}>{STATUS_LABEL[item.status] ?? item.status}</span>
      </div>
      <p className="worklist-assignment">
        <span className="mono">{item.reference}</span>
        {item.concernLabel && <span>· {item.concernLabel}</span>}
        {item.assignmentSource && (
          <span className="muted">
            · {item.assignmentSource === "automatic" ? "assigned automatically" : "assigned by a coordinator"}
          </span>
        )}
      </p>
      {item.status === "unassigned" && (
        <Banner variant="warning">
          Nobody could be given this item: no active {item.assignedRole ? roleLabel(item.assignedRole) : "staff member"} is
          available. {coordinates ? "Assign it below." : "A coordinator or the Admin assigns it."}
        </Banner>
      )}
      <dl className="details">
        <dt>Patient</dt>
        <dd>{item.patientName || "—"}</dd>
        <dt>MRN</dt>
        <dd>
          <Link className="mono" to={`/patients/${item.patientToken}`}>
            {item.patientToken}
          </Link>
        </dd>
        <dt>Hospital</dt>
        <dd>{item.hospital || "—"}</dd>
        {item.careGapCode && (
          <>
            <dt>Care gap</dt>
            <dd>{gapLabel(item.careGapCode)}</dd>
          </>
        )}
        {open && item.suggestedSlot && (
          <>
            <dt>Available slot</dt>
            <dd>
              {formatSlotStart(item.suggestedSlot.start).date} · {formatSlotStart(item.suggestedSlot.start).time}
            </dd>
          </>
        )}
        <dt>Campaign</dt>
        <dd>{item.campaignName}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(item.updatedAt)}</dd>
        {item.callbackAt && (
          <>
            <dt>Call back</dt>
            <dd>{formatDateTime(item.callbackAt)}</dd>
          </>
        )}
        <dt>Assigned to</dt>
        <dd>
          {/* Items are assigned automatically: shown as text. Only an item nobody could be given
              (the unassigned queue) is assigned by hand, by a coordinator or the Admin. */}
          {open && assignees && !item.assignedToId ? (
            <select
              className="assign-select"
              aria-label={`Assigned to, for ${label}`}
              value={item.assignedToId ?? ""}
              disabled={pending}
              onChange={(event) => void assign(event.target.value)}
            >
              <option value="">Choose who handles it</option>
              {/* Someone no longer in the list (e.g. disabled) still shows until changed. */}
              {item.assignedToId && !assignees.some((person) => person.id === item.assignedToId) && (
                <option value={item.assignedToId}>{item.assignedTo}</option>
              )}
              {assignees.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name} ({roleLabel(person.role)})
                </option>
              ))}
            </select>
          ) : item.assignedTo ? (
            <>
              {item.assignedTo}
              {item.assignedRole && <span className="muted"> ({roleLabel(item.assignedRole)})</span>}
            </>
          ) : (
            <span className="muted">
              Unassigned{item.assignedRole ? ` · needs a ${roleLabel(item.assignedRole)}` : ""}
            </span>
          )}
        </dd>
        {item.resolutionNotes && (
          <>
            <dt>Resolution</dt>
            <dd>
              {item.resolutionNotes} {item.resolvedBy && <span className="muted">({item.resolvedBy})</span>}
            </dd>
          </>
        )}
      </dl>
      {item.sourceConversationId && (
        <Link to={`/conversations/${item.sourceConversationId}`}>
          <Icon name="conversations" size={15} />
          Read the call
        </Link>
      )}
      {error && <Banner variant="error">{error}</Banner>}

      {open && (
        <div className="item-actions">
          {canStart && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={pending}
              onClick={() => void act(() => api.startWorklistItem(item.id), "Work started: the item is in progress.")}
            >
              Start Work
            </button>
          )}
          {canResolve && !resolving && (
            <button type="button" className="btn" disabled={pending} onClick={() => setResolving(true)}>
              Resolve
            </button>
          )}
          {can(user.role, "manageAppointments") && !booking && (
            <button type="button" className="btn" onClick={() => setBooking(true)}>
              Book appointment
            </button>
          )}
          {canChat && (
            <Link className="btn" to={chatLinkForItem(item.campaignId ?? "", item.memberId, item.id, true)}>
              <Icon name="chat" size={15} />
              Start Chat
            </Link>
          )}
        </div>
      )}

      {open && coordinates && (
        <form className="inline-form" onSubmit={saveCallback} aria-label={`Callback time for ${label}`}>
          <FormField label="Call back at">
            {(props) => <input {...props} type="datetime-local" value={callback} onChange={(e) => setCallback(e.target.value)} />}
          </FormField>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={pending || !callback}>
              Save callback time
            </button>
          </div>
        </form>
      )}

      {resolving && (
        <form className="inline-form" onSubmit={handleResolve} aria-label={`Resolve ${label}`} noValidate>
          <FormField label="What was done" error={notesError}>
            {(props) => <textarea {...props} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />}
          </FormField>
          <label className="check">
            <input type="checkbox" checked={callAgain} onChange={(e) => setCallAgain(e.target.checked)} />
            Call this patient again
          </label>
          <p className="muted">
            Tick it when the patient still needs the visit and the agent should try again, e.g. the callback did not
            reach them or the phone number was confirmed. Leave it unticked when the matter is finished.
          </p>
          <div className="form-actions">
            <button type="submit" className="btn btn-primary" disabled={pending}>
              Mark resolved
            </button>
            <button type="button" className="btn" onClick={() => setResolving(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {booking && (
        <BookAppointmentForm
          memberId={item.memberId}
          patientToken={item.patientToken}
          careGapCode={item.careGapCode}
          onCancel={() => setBooking(false)}
          onBooked={(appointment) => {
            setBooking(false);
            onChanged(`Appointment booked. Confirmation ${appointment.confirmationId}.`);
          }}
        />
      )}
    </article>
  );
}
