import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import type { ChatChoice, ChatConversation, ChatReply, ChatThread, ChatThreadRow } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { StatusBadge } from "../../components/StatusBadge";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import { formatClock, formatDateTime, formatDayLong, humanize, roleLabel } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useCurrentUser } from "../auth/AuthContext";
import { chatLinkForItem } from "./chatLinks";
import { useCareGapLabels } from "../campaigns/useCareGapLabels";

const ENGINE_LABEL = { scripted: "Approved-script agent", realtime: "Realtime voice agent (LLM)" } as const;

/**
 * Chat with the voice agent as one of a campaign's patients. Each patient has one thread; every
 * conversation in it goes through the same agent, campaign rules and records as the agent's phone
 * calls, and is saved message by message. The right-hand panel shows what the rest of the system
 * (Worklist, Appointments, campaign status) now holds for the patient, straight from the database.
 */
export function ChatPage() {
  const user = useCurrentUser();
  const [params] = useSearchParams();
  const linkedMember = params.get("member") ?? "";
  const itemId = params.get("item");
  // Opened from a Worklist item (Open Chat): just that patient's thread, for everyone. The
  // campaign's patient list is for people who run campaigns, opening Chat from the menu.
  if (itemId || !can(user.role, "runCampaigns")) {
    return <LinkedThread key={`${linkedMember}-${itemId ?? ""}`} memberId={linkedMember} itemId={itemId} />;
  }
  return <ChatWithLists linkedCampaign={params.get("campaign") ?? ""} linkedMember={linkedMember} />;
}

function BackToWorklist({ itemId }: { itemId: string | null }) {
  return (
    <Link className="chat-back" to={itemId ? `/worklist?item=${encodeURIComponent(itemId)}` : "/worklist"}>
      ← Back to the Worklist item
    </Link>
  );
}

/** One line saying whose behalf the chat is on: the Worklist item it was started from. */
function OnBehalfOfItem({ itemId }: { itemId: string }) {
  const api = useApi();
  const load = useCallback(() => api.getWorklistItem(itemId), [api, itemId]);
  const loaded = useAsync(load).state;
  const item = loaded.status === "success" ? loaded.data : null;
  return (
    <p className="chat-on-behalf" role="note">
      <Icon name="worklist" size={16} />
      <span>
        Chat on behalf of Worklist item <strong className="mono">{item?.reference ?? "…"}</strong>
        {item && (
          <>
            {" "}
            · {item.concernLabel ?? item.reason}
            {item.assignedTo && <> · handled by {item.assignedTo}</>}
          </>
        )}
      </span>
    </p>
  );
}

/** Someone working the Worklist continues the conversation with their item's patient. */
function LinkedThread({ memberId, itemId }: { memberId: string; itemId: string | null }) {
  const [params, setParams] = useSearchParams();
  // Start Chat on the item: start the conversation once, then drop the flag from the address so a
  // reload does not start another one.
  const [autoStart] = useState(() => params.get("start") === "1");
  useEffect(() => {
    if (!params.has("start")) return;
    const next = new URLSearchParams(params);
    next.delete("start");
    setParams(next, { replace: true });
  }, [params, setParams]);

  return (
    <>
      <PageHeader
        title="Chat"
        description="Continue the conversation with the patient of your Worklist item. Every message is saved straight away: bookings reach Appointments, escalations the Worklist."
      />
      <BackToWorklist itemId={itemId} />
      {itemId && <OnBehalfOfItem itemId={itemId} />}
      {memberId ? (
        <div className="chat-layout chat-layout-single">
          <ThreadPanel
            memberId={memberId}
            worklistItemId={itemId ?? undefined}
            onChanged={() => undefined}
            autoStart={autoStart}
          />
        </div>
      ) : (
        <Banner variant="info">Use Start Chat on a Worklist item to talk with its patient.</Banner>
      )}
    </>
  );
}

function ChatWithLists({ linkedCampaign, linkedMember }: { linkedCampaign: string; linkedMember: string }) {
  const api = useApi();
  const [campaignId, setCampaignId] = useState(linkedCampaign);
  const [memberId, setMemberId] = useState(linkedCampaign ? linkedMember : "");
  const [search, setSearch] = useState("");

  const loadCampaigns = useCallback(
    async () => (await api.listCampaigns()).filter((campaign) => campaign.status === "running"),
    [api],
  );
  const campaigns = useAsync(loadCampaigns).state;
  const loadThreads = useCallback(
    () => (campaignId ? api.listChatThreads(campaignId) : Promise.resolve([] as ChatThreadRow[])),
    [api, campaignId],
  );
  const threads = useAsync(loadThreads);

  const visible = useMemo(() => {
    if (threads.state.status !== "success") return [];
    const term = search.trim().toLowerCase();
    // Patients the agent can talk to now come first; the others show why not.
    return threads.state.data
      .filter((row) => !term || row.patientName.toLowerCase().includes(term) || row.patientToken.toLowerCase().includes(term))
      .sort((a, b) => Number(b.canChat || Boolean(b.liveConversationId)) - Number(a.canChat || Boolean(a.liveConversationId)));
  }, [threads.state, search]);

  return (
    <>
      <PageHeader
        title="Chat"
        description="Play the patient and talk to the voice agent as it would speak on a call. Every message goes through the campaign's agent and is saved straight away: escalations reach the Worklist, bookings reach Appointments."
      />
      <form className="card filter-bar" aria-label="Choose a campaign" onSubmit={(event) => event.preventDefault()}>
        <FormField label="Campaign">
          {(props) => (
            <select
              {...props}
              value={campaignId}
              onChange={(event) => {
                setCampaignId(event.target.value);
                setMemberId("");
              }}
            >
              <option value="">Choose a running campaign</option>
              {campaigns.status === "success" &&
                campaigns.data.map((campaign) => (
                  <option key={campaign.id} value={campaign.id}>
                    {campaign.name}
                  </option>
                ))}
            </select>
          )}
        </FormField>
      </form>
      {campaigns.status === "success" && campaigns.data.length === 0 && (
        <Banner variant="info">No campaign is running. Approve and start a campaign first.</Banner>
      )}

      {campaignId && (
        <div className="chat-layout">
          <section className="card chat-threads" aria-label="Patients">
            <h2>Patients</h2>
            <FormField label="Find a patient">
              {(props) => (
                <input
                  {...props}
                  type="search"
                  value={search}
                  placeholder="Name or MRN"
                  onChange={(event) => setSearch(event.target.value)}
                />
              )}
            </FormField>
            <AsyncView
              state={threads.state}
              onRetry={threads.reload}
              loadingLabel="Loading the campaign's patients"
              isEmpty={(rows) => rows.length === 0}
              emptyTitle="No patients"
              emptyMessage="This campaign has no eligible patients."
            >
              {() => (
                <ul className="chat-thread-list">
                  {visible.length === 0 && (
                    <li className="chat-thread-none muted">No patient matches “{search.trim()}”.</li>
                  )}
                  {visible.map((row) => (
                    <li key={row.memberId}>
                      <button
                        type="button"
                        className="chat-thread-button"
                        aria-current={row.memberId === memberId ? "true" : undefined}
                        title={row.canChat ? undefined : (row.whyNot ?? undefined)}
                        onClick={() => setMemberId(row.memberId)}
                      >
                        <span className="chat-thread-name">
                          <span className="chat-thread-patient">{row.patientName}</span>
                          <span className="mono muted chat-thread-mrn">{row.patientToken}</span>
                        </span>
                        <span className="chat-thread-meta">
                          {row.liveConversationId ? (
                            <span className="badge badge-in_progress">Live</span>
                          ) : row.canChat ? (
                            <span className="badge badge-approved">Ready to chat</span>
                          ) : (
                            <StatusBadge value={row.memberStatus} />
                          )}
                          {row.conversationCount > 0 && <span className="muted">{row.conversationCount} conv.</span>}
                          {row.openWorklistItems > 0 && (
                            <span className="badge badge-escalated">{row.openWorklistItems} on worklist</span>
                          )}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </AsyncView>
          </section>
          {memberId ? (
            <ThreadPanel key={memberId} memberId={memberId} onChanged={threads.refresh} withList />
          ) : (
            <section className="card chat-main" aria-label="Conversation">
              <div className="chat-empty">
                <span className="chat-empty-icon" aria-hidden="true">
                  <Icon name="chat" size={22} />
                </span>
                <p className="chat-empty-title">No thread open</p>
                <p className="muted">Choose a patient to open their thread.</p>
              </div>
            </section>
          )}
        </div>
      )}
    </>
  );
}

/** One patient's thread: past conversations, the live one, and what the system now holds. */
export function ThreadPanel({
  memberId,
  worklistItemId,
  onChanged,
  withList = false,
  autoStart = false,
}: {
  memberId: string;
  /** Opened from this open Worklist item (Start Chat): one continuous chat with the patient. */
  worklistItemId?: string;
  onChanged: () => void;
  /** Shown beside the campaign's patient list (Chat from the menu), not from a Worklist item. */
  withList?: boolean;
  /** Start Chat: the conversation starts as soon as the thread is loaded (the agent speaks first). */
  autoStart?: boolean;
}) {
  const api = useApi();
  const load = useCallback(() => api.getChatThread(memberId, worklistItemId), [api, memberId, worklistItemId]);
  const loaded = useAsync(load);
  const [thread, setThread] = useState<ChatThread | null>(null);
  const [notices, setNotices] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const [pendingLine, setPendingLine] = useState<string | null>(null);
  // The buttons under the agent's latest line (null: use the thread's, e.g. after a refresh).
  const [choices, setChoices] = useState<ChatChoice[] | null>(null);
  // The conversation that just ended: it stays on screen, read-only, with its result.
  const [finishedId, setFinishedId] = useState<string | null>(null);
  const talk = useAction();
  const inputRef = useRef<HTMLInputElement>(null);

  // The latest reply's thread, else what was loaded (a Refresh clears the reply's copy).
  const current = thread ?? (loaded.state.status === "success" ? loaded.state.data : null);
  const live = current?.conversations.find((conversation) => conversation.live) ?? null;
  // With no live conversation, the latest one stays open on screen (transcript and result),
  // also when the patient is opened again later, not folded away among the earlier ones.
  const latest = current?.conversations[current.conversations.length - 1] ?? null;
  const finished =
    (!live && (current?.conversations.find((row) => row.id === finishedId) ?? (latest && !latest.live ? latest : null))) ||
    null;
  const past = current?.conversations.filter((conversation) => !conversation.live && conversation.id !== finished?.id) ?? [];
  const shownChoices = live ? (choices ?? current?.choices ?? []) : [];
  // From a Worklist item it is one chat: the earlier conversations stay open in the same window,
  // above the current one, instead of folded away as transcripts to click open.
  const continuous = Boolean(worklistItemId);
  const earlier = continuous ? past : [];

  async function act(action: () => Promise<ChatReply>) {
    const result = await talk.run(action);
    setPendingLine(null);
    if (!result) return;
    setThread(result.thread);
    setNotices(result.notices);
    setChoices(result.choices);
    setFinishedId(result.ended ? result.conversationId : null);
    onChanged();
  }

  // Start Chat: once, when the thread has loaded, start the conversation if none is live.
  const autoStarted = useRef(false);
  const loadedThread = loaded.state.status === "success" ? loaded.state.data : null;
  useEffect(() => {
    if (!autoStart || autoStarted.current || !loadedThread) return;
    const timer = setTimeout(() => {
      autoStarted.current = true;
      const alreadyLive = loadedThread.conversations.some((conversation) => conversation.live);
      if (loadedThread.canChat && !alreadyLive) void act(() => api.startChat(memberId, worklistItemId));
    }, 0);
    return () => clearTimeout(timer);
    // act is recreated each render; this runs once per panel by design.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart, loadedThread]);

  async function say(text: string) {
    if (!text || !live) return;
    setPendingLine(text);
    await act(() => api.sendChatMessage(live.id, text, worklistItemId));
    inputRef.current?.focus(); // ready for the next line without reaching for the mouse
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setDraft("");
    await say(text);
  }

  if (!current) {
    return (
      <section className="card chat-main" aria-label="Conversation">
        <AsyncView state={loaded.state} onRetry={loaded.reload} loadingLabel="Opening the thread">
          {() => null}
        </AsyncView>
      </section>
    );
  }

  return (
    <>
      <section className="card chat-main" aria-label="Conversation">
        <header className="chat-header">
          <div className="chat-header-main">
            <h2>{current.patient.fullName}</h2>
            <p className="muted chat-header-meta">
              <span className="mono">{current.patient.id}</span>
              <span aria-hidden="true">·</span>
              <span>{current.campaignName}</span>
              <span aria-hidden="true">·</span>
              <span className="chat-engine">{ENGINE_LABEL[current.agentEngine]}</span>
            </p>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => {
              setThread(null);
              loaded.refresh();
            }}
          >
            Refresh
          </button>
        </header>
        <p className="call-hint">
          <Icon name="info" size={15} />
          <span>
            You are the patient. For the identity check, give the date of birth{" "}
            <strong className="mono nowrap">{current.patient.dateOfBirth}</strong>
          {current.agentEngine === "scripted" && (
            <>
              {" "}
              and ZIP code <strong className="mono nowrap">{current.patient.zipCode}</strong> (e.g.{" "}
              <span className="mono nowrap">
                {current.patient.dateOfBirth} and {current.patient.zipCode}
              </span>
              )
            </>
          )}
          .
          </span>
        </p>

        {past.length > 0 && !continuous && (
          <div className="chat-history" aria-label="Earlier conversations">
            {past.map((conversation) => (
              <PastConversation key={conversation.id} conversation={conversation} />
            ))}
          </div>
        )}

        {live ? (
          <>
            <div className="chat-window">
              <p className={`call-status${current.waitingForPerson ? " call-status-waiting" : ""}`} role="status">
                <span className="call-status-dot" aria-hidden="true" />
                <span>
                  {current.waitingForPerson
                    ? "Handed to a person: it is on the Worklist. The agent holds the line."
                    : "Conversation in progress."}
                </span>
                {live.verified && <span className="badge badge-approved">Identity verified</span>}
              </p>
              <Transcript
                conversation={live}
                earlier={earlier}
                pendingLine={pendingLine}
                answering={talk.pending}
                label="Live conversation"
              />
            </div>
            {shownChoices.length > 0 && (
              <div className="chat-choices" role="group" aria-label="Choose an answer">
                {shownChoices.map((choice) => (
                  <button
                    key={`${choice.kind}-${choice.value}`}
                    type="button"
                    className={`btn btn-sm${choice.label === "Confirm Booking" ? " chat-choice-confirm" : ""}`}
                    disabled={talk.pending}
                    onClick={() => void say(choice.value)}
                  >
                    {choice.label}
                  </button>
                ))}
              </div>
            )}
            {notices.map((notice) => (
              <Banner key={notice} variant="warning">
                {notice}
              </Banner>
            ))}
            {talk.error && <Banner variant="error">{talk.error}</Banner>}
            <form className="call-reply chat-composer" onSubmit={send} aria-label="Reply as the patient">
              <FormField label="What the patient says">
                {(props) => (
                  <input
                    {...props}
                    ref={inputRef}
                    type="text"
                    autoComplete="off"
                    value={draft}
                    maxLength={1000}
                    disabled={talk.pending}
                    placeholder="e.g. yes, this is me"
                    onChange={(event) => setDraft(event.target.value)}
                  />
                )}
              </FormField>
              <div className="chat-composer-actions">
                <button type="submit" className="btn btn-primary" disabled={talk.pending || !draft.trim()}>
                  <Icon name="send" size={16} /> Send
                </button>
                <button
                  type="button"
                  className="btn chat-hangup"
                  disabled={talk.pending}
                  onClick={() => void act(() => api.endChat(live.id, worklistItemId))}
                >
                  Hang up
                </button>
              </div>
            </form>
          </>
        ) : finished ? (
          <>
            <div className="chat-window">
              <p className="call-status" role="status">
                <span className="call-status-dot" aria-hidden="true" />
                <span>Conversation completed. The transcript stays here for review.</span>
                {finished.verified && <span className="badge badge-approved">Identity verified</span>}
              </p>
              <Transcript conversation={finished} earlier={earlier} label="Completed conversation" />
            </div>
            {notices.map((notice) => (
              <Banner key={notice} variant="warning">
                {notice}
              </Banner>
            ))}
            {talk.error && <Banner variant="error">{talk.error}</Banner>}
            {!current.canChat && current.whyNot && (
              <>
                <Banner variant="info">{current.whyNot}</Banner>
                {!worklistItemId && <ContinueFromItem thread={current} />}
              </>
            )}
            <CompletionCard
              conversation={finished}
              thread={current}
              canStartAgain={current.canChat}
              starting={talk.pending}
              onStartAgain={() => void act(() => api.startChat(memberId, worklistItemId))}
              withList={withList}
            />
            <form className="call-reply chat-composer" aria-label="Reply as the patient" onSubmit={(event) => event.preventDefault()}>
              <FormField label="What the patient says" hint="The conversation has ended: the transcript is read-only.">
                {(props) => <input {...props} type="text" value="" disabled placeholder="Conversation completed" readOnly />}
              </FormField>
            </form>
          </>
        ) : (
          <div className="chat-start">
            {talk.error && <Banner variant="error">{talk.error}</Banner>}
            {notices.map((notice) => (
              <Banner key={notice} variant="warning">
                {notice}
              </Banner>
            ))}
            {current.canChat ? (
              <>
                {current.timingNotes.length > 0 && (
                  <p className="muted">
                    A scheduled call would be held right now ({current.timingNotes.map(humanize).join(", ")}). A chat is a
                    manual conversation, so it goes ahead.
                  </p>
                )}
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={talk.pending}
                  onClick={() => void act(() => api.startChat(memberId, worklistItemId))}
                >
                  <Icon name="chat" size={16} />
                  {past.length ? "Start a new conversation" : "Start conversation"}
                </button>
                {talk.pending && (
                  <p className="muted chat-typing" role="status">
                    <TypingDots /> The agent is calling…
                  </p>
                )}
              </>
            ) : (
              <>
                <Banner variant="info">{current.whyNot ?? "This patient cannot be contacted now."}</Banner>
                {!worklistItemId && <ContinueFromItem thread={current} />}
              </>
            )}
          </div>
        )}
      </section>
      <SystemPanel thread={current} />

    </>
  );
}

/**
 * Chat from the menu, for a patient held back by an open Worklist item: continue from that item
 * (the same as Open Chat on it), so the person handling it can carry on the conversation.
 */
function ContinueFromItem({ thread }: { thread: ChatThread }) {
  const user = useCurrentUser();
  const [params] = useSearchParams();
  if (params.get("item")) return null; // already continuing from an item
  const item = thread.worklist.find((row) => row.status !== "resolved" && row.type !== "callback");
  const allowed = can(user.role, "runCampaigns") || can(user.role, "actOnWorklist");
  if (!item || !allowed) return null;
  return (
    <p>
      <Link className="btn btn-primary" to={chatLinkForItem(thread.campaignId, thread.memberId, item.id)}>
        <Icon name="chat" size={16} />
        Continue from Worklist item {item.reference}
      </Link>
    </p>
  );
}

const OUTCOME_WORDS: Record<string, string> = {
  appointment_scheduled: "Appointment booked",
  callback_requested: "Callback scheduled",
  escalated: "Human follow-up required",
  refused: "Patient declined",
  completed: "Already done (waiting for records)",
  unreachable: "Not reached",
  verification_failed: "Identity not verified",
};

/**
 * What the conversation that just ended produced, straight from the saved records: the outcome,
 * the visit it booked (date, time, confirmation) or the worklist item it handed to a person (who
 * it went to), and the next action. The transcript above stays readable for review.
 */
function CompletionCard({
  conversation,
  thread,
  canStartAgain,
  starting,
  onStartAgain,
  withList,
}: {
  conversation: ChatConversation;
  thread: ChatThread;
  canStartAgain: boolean;
  starting: boolean;
  onStartAgain: () => void;
  withList: boolean;
}) {
  const appointment = thread.appointments.find((row) => row.conversationId === conversation.id) ?? null;
  const item = thread.worklist.find((row) => row.conversationId === conversation.id) ?? null;
  const needsPerson = item !== null && item.type !== "callback";
  const barrier = conversation.findings.find((finding) => finding.category === "barrier");
  return (
    <section
      className={`chat-complete${needsPerson ? " chat-complete-human" : ""}`}
      aria-label="Conversation completed"
      role="status"
    >
      <h3>
        <Icon name={needsPerson ? "info" : "success"} size={18} /> Conversation completed
      </h3>
      <dl>
        <dt>Outcome</dt>
        <dd>{conversation.outcome ? (OUTCOME_WORDS[conversation.outcome] ?? humanize(conversation.outcome)) : "—"}</dd>
        {appointment && (
          <>
            <dt>Appointment</dt>
            <dd>
              {formatDayLong(appointment.start)} at {formatClock(appointment.start)}
            </dd>
            <dt>Confirmation</dt>
            <dd className="mono">{appointment.confirmationId}</dd>
          </>
        )}
        {item && (
          <>
            <dt>Reason</dt>
            <dd>{barrier ? `${barrier.label} barrier` : (item.concernLabel ?? item.reason)}</dd>
            {item.callbackAt && (
              <>
                <dt>Call back</dt>
                <dd>
                  {formatDayLong(item.callbackAt)} at {formatClock(item.callbackAt)}
                </dd>
              </>
            )}
            <dt>Assigned to</dt>
            <dd>
              {item.assignedTo
                ? `${item.assignedTo}${item.assignedRole ? ` (${roleLabel(item.assignedRole)})` : ""}`
                : `Unassigned: waiting for a ${item.assignedRole ? roleLabel(item.assignedRole) : "coordinator"}`}
            </dd>
            <dt>Worklist item</dt>
            <dd className="mono">{item.reference}</dd>
          </>
        )}
        <dt>Next action</dt>
        <dd>{conversation.nextAction || (appointment ? "Track appointment attendance" : "—")}</dd>
      </dl>
      <div className="chat-complete-actions">
        {item && (
          <Link className="btn btn-primary" to={`/worklist?item=${item.id}`}>
            Open Worklist Item
          </Link>
        )}
        {/* The patient list stays on the left, so there is no "Select Another Patient". */}
        {withList && (
          <Link className="btn" to={`/campaigns/${thread.campaignId}`}>
            Return to Campaign
          </Link>
        )}
        {canStartAgain && (
          <button type="button" className="btn" disabled={starting} onClick={onStartAgain}>
            Start another conversation
          </button>
        )}
      </div>
    </section>
  );
}

function turnLines(conversation: ChatConversation) {
  return conversation.turns.flatMap((turn) => {
    const lines = [];
    if (turn.patientText !== null) {
      lines.push(
        <li key={`${conversation.id}-${turn.sequence}-p`} className="call-turn call-patient">
          <span className="call-speaker">Patient</span>
          <span className="call-text">{turn.patientText}</span>
          {turn.safetyFlag !== "none" && <span className="badge badge-escalated">Safety: {humanize(turn.safetyFlag)}</span>}
        </li>,
      );
    }
    if (turn.agentText) {
      lines.push(
        <li key={`${conversation.id}-${turn.sequence}-a`} className="call-turn call-agent">
          <span className="call-speaker">Agent</span>
          <span className="call-text">{turn.agentText}</span>
        </li>,
      );
    }
    return lines;
  });
}

/** A divider in the one continuous chat: where a conversation ended and the next one started. */
function ConversationDivider({ conversation, ended }: { conversation: ChatConversation; ended: boolean }) {
  const outcome = conversation.outcome ? (OUTCOME_WORDS[conversation.outcome] ?? humanize(conversation.outcome)) : null;
  return (
    <li className="chat-divider" role="separator">
      <span>
        {ended
          ? `Ended${outcome ? `: ${outcome}` : ""}`
          : `${conversation.channel === "chat" ? "Chat" : "Call"} · ${formatDateTime(conversation.startedAt)}`}
      </span>
    </li>
  );
}

function Transcript({
  conversation,
  earlier = [],
  pendingLine,
  answering,
  label,
}: {
  conversation: ChatConversation;
  /** Earlier conversations shown above, in the same window (one continuous chat). */
  earlier?: ChatConversation[];
  pendingLine?: string | null;
  answering?: boolean;
  label: string;
}) {
  const listRef = useRef<HTMLOListElement>(null);
  useEffect(() => {
    // Keep the newest line in view as the conversation grows (and when it opens after earlier ones).
    // Smooth in browsers through the stylesheet's scroll-behavior.
    if ((conversation.live || earlier.length > 0) && listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [conversation, earlier.length, pendingLine, answering]);
  return (
    <ol
      ref={listRef}
      className="call-turns"
      aria-label={label}
      aria-live={conversation.live ? "polite" : undefined}
    >
      {earlier.flatMap((row) => [
        <ConversationDivider key={`${row.id}-start`} conversation={row} ended={false} />,
        ...turnLines(row),
        <ConversationDivider key={`${row.id}-end`} conversation={row} ended />,
      ])}
      {earlier.length > 0 && <ConversationDivider conversation={conversation} ended={false} />}
      {turnLines(conversation)}
      {pendingLine && (
        <li className="call-turn call-patient call-sending">
          <span className="call-speaker">Patient</span>
          <span className="call-text">{pendingLine}</span>
        </li>
      )}
      {answering && (
        <li className="call-turn call-agent call-typing">
          <TypingDots />
          <span className="sr-only">The agent is answering…</span>
        </li>
      )}
      {conversation.turns.length === 0 && !pendingLine && !answering && (
        <li className="call-empty muted">Nothing said yet.</li>
      )}
    </ol>
  );
}

function TypingDots() {
  return (
    <span className="typing-dots" aria-hidden="true">
      <span />
      <span />
      <span />
    </span>
  );
}

function PastConversation({ conversation }: { conversation: ChatConversation }) {
  return (
    <details className="chat-past">
      <summary>
        <span>{formatDateTime(conversation.startedAt)}</span>
        <span className="badge badge-draft">{conversation.channel === "chat" ? "Chat" : "Call"}</span>
        {conversation.outcome && <StatusBadge value={conversation.outcome} />}
      </summary>
      <Transcript conversation={conversation} label="Transcript" />
      {conversation.summary && <p className="muted">{conversation.summary}</p>}
      <p>
        <Link to={`/conversations/${conversation.id}`}>Open in Conversations</Link>
      </p>
    </details>
  );
}

/** What the rest of the system now holds for this patient (the same rows the other screens read). */
function SystemPanel({ thread }: { thread: ChatThread }) {
  const gapLabel = useCareGapLabels();
  const latest = thread.conversations[thread.conversations.length - 1];
  const openItems = thread.worklist.filter((item) => item.status !== "resolved");
  return (
    <aside className="card chat-system" aria-label="What the system recorded">
      <h2>In the system now</h2>
      <dl className="details">
        <dt>Campaign status</dt>
        <dd className="chat-badges">
          <StatusBadge value={thread.memberStatus} /> <StatusBadge value={thread.workflowStatus} />
        </dd>
      </dl>
      <h3>Care gaps</h3>
      {thread.careGaps.length === 0 ? (
        <p className="muted">None.</p>
      ) : (
        <ul className="chat-facts">
          {thread.careGaps.map((gap) => (
            <li key={gap.id} className="chat-fact-row">
              <span>{gapLabel(gap.code)}</span> <StatusBadge value={gap.status} />
            </li>
          ))}
        </ul>
      )}

      <h3>
        Worklist <Link to="/worklist">open Worklist</Link>
      </h3>
      {thread.worklist.length === 0 ? (
        <p className="muted">Nothing for a person to do.</p>
      ) : (
        <ul className="chat-facts">
          {thread.worklist.map((item) => (
            <li key={item.id} className="chat-fact">
              <span className="chat-badges">
                <StatusBadge value={item.type} /> <StatusBadge value={item.status} />
              </span>
              <span>{item.reason}</span>
              <span className="muted">
                {item.reference} ·{" "}
                {item.assignedTo ? `assigned to ${item.assignedTo}` : "unassigned"}
              </span>
              {item.callbackAt && <span className="muted">Call back {formatDateTime(item.callbackAt)}</span>}
            </li>
          ))}
        </ul>
      )}
      {openItems.length > 0 && <p className="muted">{openItems.length} open item(s) waiting for staff.</p>}

      <h3>
        Appointments <Link to="/appointments">open Appointments</Link>
      </h3>
      {thread.appointments.length === 0 ? (
        <p className="muted">No visit booked.</p>
      ) : (
        <ul className="chat-facts">
          {thread.appointments.map((row) => (
            <li key={row.id} className="chat-fact">
              <span className="chat-badges">
                <StatusBadge value={row.status} /> <span className="mono muted">{row.confirmationId}</span>
              </span>
              <span>{formatDateTime(row.start)}</span>
            </li>
          ))}
        </ul>
      )}

      {latest && (
        <>
          <h3>
            Latest conversation <Link to={`/conversations/${latest.id}`}>open</Link>
          </h3>
          <dl className="details">
            <dt>Outcome</dt>
            <dd>{latest.outcome ? <StatusBadge value={latest.outcome} /> : latest.live ? "In progress" : "—"}</dd>
            <dt>Identity</dt>
            <dd>{latest.verified ? "Verified" : "Not verified"}</dd>
            {latest.nextAction && (
              <>
                <dt>Next</dt>
                <dd>{latest.nextAction}</dd>
              </>
            )}
          </dl>
          {latest.findings.length > 0 && (
            <ul className="chat-facts" aria-label="Findings">
              {latest.findings.map((finding) => (
                <li key={`${finding.code}-${finding.statedSummary ?? ""}`}>
                  {finding.isPrimary && <span className="badge badge-approved">Headline</span>} {finding.label}
                  {finding.statedSummary && <span className="muted"> · “{finding.statedSummary}”</span>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <p className="muted chat-system-note">
        <Link to={`/patients/${thread.patient.id}`}>Patient record</Link> · <Link to="/dashboard">Dashboard</Link>
      </p>
    </aside>
  );
}
