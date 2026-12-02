"""Live conversations: one patient, one engine, saved turn by turn.

This is the entry point for a conversation that happens while someone is on the other end:
today the Chat screen (a person plays the patient), later a phone line. Each conversation is a
real call in this app's records: an outreach attempt and a conversation row are created when it
starts, every exchange is written as it happens (turns, identity check, findings, escalations,
bookings), and when it ends the headline outcome closes it and moves the patient on in the
campaign, exactly as a batch call does. Nothing here is chat-specific except `channel`.

Live engines are kept in memory, keyed by conversation id (one server process). A conversation
left open by a restart is closed as dropped the next time its thread is opened.
"""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.conversation.adapters.contracts import Choice
from app.conversation.live.engines import (
    ConversationEngine,
    Exchange,
    LiveCallContext,
    ScriptedEngine,
)
from app.conversation.recorder import CallRecorder
from app.conversation.worker import _target_gap
from app.core.config import get_settings
from app.core.database import stamp, utc_now
from app.core.errors import ApiError, not_found
from app.outreach import calls
from app.outreach.batches import PERSON_CALLBACK_PREFIX
from app.outreach.call_gates import campaign_block_reason, member_block_reason
from app.outreach.enums import (
    CampaignStatus,
    EligibilityStatus,
    OutcomeStatus,
    WorkflowStatus,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.models import (
    CallOutcome,
    Campaign,
    CampaignMember,
    Conversation,
    OutreachAttempt,
    Patient,
    WorklistItem,
)
from app.outreach.outcomes import NewOutcome, record_outcomes
from app.outreach.pack import load_pack
from app.voice_agent.config import agent_settings, chat_model_settings, realtime_settings

MAX_MESSAGE_LENGTH = 1000
IN_CONVERSATION = "in_conversation"
BROWSER_CALL = "browser_call"
AGENT_CALLED_BACK = "The voice agent called back (chat) at the patient's request."
DROPPED_SUMMARY = "The conversation was interrupted (the server restarted) before it finished."

BLOCK_MESSAGES = {
    "campaign_not_running": "The campaign is not running.",
    "not_eligible": "This patient is excluded from the campaign.",
    "workflow_closed": "This patient is finished in this campaign (said no, or the care is done).",
    "waiting_on_worklist": "A worklist item for this patient is still open; a person handles "
    "the patient first. Use Start Chat on that Worklist item to continue the conversation, or "
    "resolve it (with 'Call this patient again') to talk again.",
    "paused": "The patient is paused in this campaign (e.g. a visit is booked).",
    "no_open_care_gap": "The patient has no open care gap this campaign is about.",
    "in_another_conversation": "This patient is in a conversation on another screen (Chat or "
    "Browser call). End it there first.",
}

# Engine factory hook: tests plug in a realtime engine with a fake model.
EngineFactory = Callable[[Session, LiveCallContext], ConversationEngine]
_engine_factory: EngineFactory | None = None


def use_engine_factory(factory: EngineFactory | None) -> None:
    global _engine_factory
    _engine_factory = factory


def has_engine_factory() -> bool:
    return _engine_factory is not None


@dataclass
class LiveCall:
    context: LiveCallContext
    engine: ConversationEngine
    recorder: CallRecorder
    channel: str
    lock: threading.Lock = field(default_factory=threading.Lock)
    waiting_for_person: bool = False
    choices: list[Choice] = field(default_factory=list)  # buttons under the latest agent line


_calls: dict[str, LiveCall] = {}
_registry = threading.Lock()


def live_call_for_member(campaign_member_id: str) -> LiveCall | None:
    return next(
        (c for c in list(_calls.values()) if c.context.campaign_member_id == campaign_member_id),
        None,
    )


# ---------------------------------------------------------------------- which engine
def engine_name() -> str:
    settings = get_settings()
    if settings.agent_engine == "auto":
        configured = (chat_model_settings(settings).is_configured
                      or realtime_settings(settings).is_configured)
        return "realtime" if configured else "scripted"
    return settings.agent_engine


def _build_engine(db: Session, context: LiveCallContext, prior_attempts: int) -> ConversationEngine:
    if _engine_factory is not None:
        return _engine_factory(db, context)
    if engine_name() == "realtime":
        from app.conversation.live.realtime_engine import RealtimeEngine, callback_hours

        settings = agent_settings()
        return RealtimeEngine(context, settings, callback_hours(db, settings.timezone),
                              prior_attempts=prior_attempts)
    return ScriptedEngine(context, load_pack())


# ---------------------------------------------------------------------- may we talk now?
def open_items(db: Session, campaign_member_id: str) -> list[WorklistItem]:
    return list(
        db.scalars(
            select(WorklistItem).where(
                WorklistItem.campaign_member_id == campaign_member_id,
                WorklistItem.status != WorklistStatus.RESOLVED,
            )
        )
    )


def block_reason(
    db: Session, campaign: Campaign, member: CampaignMember, handover: bool = False
) -> str | None:
    """Rules that stop a conversation outright: the same ones that stop the agent's calls.

    Timing rules (calling window, daily limit, retry spacing, attempts) do not block a chat, as
    for any manual call; `timing_notes` reports them instead.

    `handover`: opened from the patient's open Worklist item (Open Chat) by the person handling
    it. The open item no longer holds the conversation back: that person is the one continuing.
    """
    if campaign.status is not CampaignStatus.RUNNING:
        return "campaign_not_running"
    if member.eligibility_status is not EligibilityStatus.ELIGIBLE:
        return "not_eligible"
    if member.workflow_status is WorkflowStatus.CLOSED:
        return "workflow_closed"
    if member.workflow_status is WorkflowStatus.PAUSED:
        items = open_items(db, member.campaign_member_id)
        callbacks = [i for i in items if i.item_type is WorklistItemType.CALLBACK]
        if not (callbacks and len(callbacks) == len(items)) and not (handover and items):
            return "waiting_on_worklist" if items else "paused"
    if _target_gap(db, campaign.campaign_id, member.patient_id) is None:
        return "no_open_care_gap"
    return None


def timing_notes(db: Session, campaign: Campaign, member: CampaignMember) -> list[str]:
    """What would stop a scheduled call right now. A chat goes ahead anyway (manual call)."""
    reasons = [campaign_block_reason(campaign, utc_now())]
    if member.workflow_status is WorkflowStatus.OPEN:
        reasons.append(member_block_reason(db, campaign, member))
    return [r for r in reasons if r and r != "campaign_not_running"]


# ---------------------------------------------------------------------- the conversation
def load_member(db: Session, campaign_member_id: str) -> tuple[CampaignMember, Campaign, Patient]:
    member = db.get(CampaignMember, campaign_member_id)
    if member is None:
        raise not_found("Campaign member")
    campaign = db.get(Campaign, member.campaign_id)
    patient = db.get(Patient, member.patient_id)
    if campaign is None or patient is None:
        raise not_found("Campaign member")
    return member, campaign, patient


def start(
    db: Session,
    actor_id: str | None,
    campaign_member_id: str,
    channel: str = "chat",
    handover: bool = False,
) -> tuple[str, Exchange, bool]:
    """Starts a conversation with this campaign member, or continues the one in progress.
    Returns (conversation id, what the agent said, whether it is a new conversation).

    `handover` (Open Chat from a Worklist item): the open item does not block the conversation,
    and it stays open: the person handling it resolves it when the matter is done."""
    with _registry:
        existing = live_call_for_member(campaign_member_id)
    if existing is not None:
        if existing.channel != channel:
            raise _busy_elsewhere()
        return existing.context.conversation_id, Exchange(), False
    call = _open(db, actor_id, campaign_member_id, channel, handover,
                 lambda context, prior: _build_engine(db, context, prior))
    exchange = call.engine.start(db)
    _after_exchange(db, actor_id, call, exchange)
    if not exchange.ended:
        with _registry:
            _calls[call.context.conversation_id] = call
    return call.context.conversation_id, exchange, True


def _open(
    db: Session,
    actor_id: str | None,
    campaign_member_id: str,
    channel: str,
    handover: bool,
    build: Callable[[LiveCallContext, int], ConversationEngine],
) -> LiveCall:
    """The checks and records every live conversation starts with, whatever the line: the patient
    may be called, an outreach attempt and a conversation row, the patient marked as talking."""
    close_orphans(db, campaign_member_id)
    member, campaign, patient = load_member(db, campaign_member_id)
    reason = block_reason(db, campaign, member, handover)
    if reason is not None:
        raise ApiError(409, reason, BLOCK_MESSAGES[reason])
    if not handover:
        _take_due_callback(db, actor_id, member)
    gap = _target_gap(db, campaign.campaign_id, member.patient_id)
    assert gap is not None  # checked by block_reason
    prior = db.scalar(
        select(func.count()).where(OutreachAttempt.campaign_member_id == campaign_member_id)
    )
    attempt = calls.create_attempt(db, actor_id, campaign_member_id)
    conversation = calls.open_conversation(db, actor_id, attempt.attempt_id)
    context = LiveCallContext(
        campaign_id=campaign.campaign_id,
        campaign_member_id=campaign_member_id,
        attempt_id=attempt.attempt_id,
        conversation_id=conversation.conversation_id,
        patient_id=patient.patient_id,
        first_name=patient.first_name,
        date_of_birth=patient.date_of_birth,
        zip_code=patient.zip_code,
        phone_number=patient.phone_number,
        language=patient.preferred_language,
        care_gap_id=gap.care_gap_id,
        care_gap_code=gap.care_gap_code,
        campaign_dates=(campaign.start_date, campaign.end_date),
        timezone=agent_settings().timezone,
    )
    engine = build(context, prior or 0)
    conversation.channel = channel
    conversation.agent_engine = engine.name
    member.member_status = IN_CONVERSATION
    stamp(member, actor_id)
    log_audit(db, actor_id, f"{channel}.start", "conversation", conversation.conversation_id,
              f"{engine.name} agent")
    return LiveCall(context, engine,
                    CallRecorder(attempt.attempt_id, conversation.conversation_id,
                                 gap.care_gap_id, live=True), channel)


# ---------------------------------------------------------------------- a voice call
def _busy_elsewhere() -> ApiError:
    return ApiError(409, "in_another_conversation", BLOCK_MESSAGES["in_another_conversation"])


def open_voice_call(
    db: Session,
    actor_id: str | None,
    campaign_member_id: str,
    build: Callable[[LiveCallContext, int], ConversationEngine],
) -> LiveCall:
    """A Browser call: the same checks and records as a chat, then the call runs on its own line
    (the caller saves progress with `sync_voice_call` and ends with `finish_voice_call`)."""
    with _registry:
        if live_call_for_member(campaign_member_id) is not None:
            raise _busy_elsewhere()
    call = _open(db, actor_id, campaign_member_id, BROWSER_CALL, False, build)
    with _registry:
        _calls[call.context.conversation_id] = call
    return call


def sync_voice_call(db: Session, call: LiveCall) -> None:
    """Saves what has been said and decided so far, so the other screens follow the call live."""
    call.engine.catch_up()  # type: ignore[attr-defined]
    call.recorder.sync(db, call.engine.progress())


def finish_voice_call(db: Session, actor_id: str | None, call: LiveCall) -> None:
    sync_voice_call(db, call)
    _finish(db, actor_id, call)


def say(db: Session, actor_id: str | None, conversation_id: str, text: str) -> Exchange:
    text = text.strip()
    if not text:
        raise ApiError(422, "empty_message", "Type what the patient says")
    if len(text) > MAX_MESSAGE_LENGTH:
        raise ApiError(422, "message_too_long", f"At most {MAX_MESSAGE_LENGTH} characters")
    call = _require_live(db, conversation_id)
    with call.lock:
        if conversation_id not in _calls:
            raise ApiError(409, "conversation_ended", "This conversation has ended")
        recorder = copy.deepcopy(call.recorder)
        try:
            exchange = call.engine.patient_says(db, text)
            _after_exchange(db, actor_id, call, exchange)
        except Exception:
            call.recorder = recorder  # the request rolls back: so does what was marked saved
            raise
    return exchange


def end(db: Session, actor_id: str | None, conversation_id: str) -> Exchange:
    """The patient's side hangs up (the End button on the Chat screen)."""
    call = _require_live(db, conversation_id)
    with call.lock:
        if conversation_id not in _calls:
            raise ApiError(409, "conversation_ended", "This conversation has ended")
        exchange = call.engine.hang_up(db)
        exchange.ended = True
        _after_exchange(db, actor_id, call, exchange)
    return exchange


def _require_live(db: Session, conversation_id: str) -> LiveCall:
    call = _calls.get(conversation_id)
    if call is not None:
        if call.channel == BROWSER_CALL:
            raise _busy_elsewhere()
        return call
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise not_found("Conversation")
    if conversation.ended_at is None:
        _close_dropped(db, conversation)
        raise ApiError(409, "conversation_lost",
                       "This conversation was interrupted and has been closed. Start a new one.")
    raise ApiError(409, "conversation_ended", "This conversation has ended")


def _after_exchange(db: Session, actor_id: str | None, call: LiveCall, exchange: Exchange) -> None:
    call.waiting_for_person = call.waiting_for_person or exchange.waiting_for_person
    call.choices = list(exchange.choices)
    call.recorder.sync(db, call.engine.progress())
    if exchange.ended:
        _finish(db, actor_id, call)


def _finish(db: Session, actor_id: str | None, call: LiveCall) -> None:
    final = call.engine.final(db)
    conversation = call.recorder.finish(
        db, final.progress, summary=final.summary, metrics=final.metrics, callback=final.callback
    )
    log_audit(db, actor_id, f"{call.channel}.end", "conversation", conversation.conversation_id,
              conversation.outcome_status.value if conversation.outcome_status else None)
    with _registry:
        _calls.pop(call.context.conversation_id, None)


def _take_due_callback(db: Session, actor_id: str | None, member: CampaignMember) -> None:
    """Talking to a patient who asked for a callback IS that callback: the item is resolved and
    the patient is back in the calls, as when the agent makes a booked callback itself."""
    if member.workflow_status is not WorkflowStatus.PAUSED:
        return
    for item in open_items(db, member.campaign_member_id):
        if item.reason.startswith(PERSON_CALLBACK_PREFIX):
            continue  # a PERSON owes this patient a call (the time limit): the chat doesn't make it
        item.status = WorklistStatus.RESOLVED
        item.resolution_notes = AGENT_CALLED_BACK
        stamp(item, actor_id)
        log_audit(db, actor_id, "worklist.agent_callback", "worklist_item", item.worklist_item_id)
    member.workflow_status = WorkflowStatus.OPEN
    stamp(member, actor_id)


# ---------------------------------------------------------------------- after a restart
def close_orphans(db: Session, campaign_member_id: str | None = None) -> int:
    query = (
        select(Conversation)
        .join(OutreachAttempt, OutreachAttempt.attempt_id == Conversation.attempt_id)
        .where(Conversation.ended_at.is_(None), Conversation.channel != "voice")
    )
    if campaign_member_id is not None:
        query = query.where(OutreachAttempt.campaign_member_id == campaign_member_id)
    closed = 0
    for conversation in db.scalars(query).all():
        if conversation.conversation_id not in _calls:
            _close_dropped(db, conversation)
            closed += 1
    return closed


def _close_dropped(db: Session, conversation: Conversation) -> None:
    has_primary = db.scalar(
        select(func.count()).select_from(CallOutcome).where(
            CallOutcome.attempt_id == conversation.attempt_id, CallOutcome.is_primary
        )
    )
    if not has_primary:
        record_outcomes(db, None, conversation.attempt_id,
                        [NewOutcome("CALL_DROPPED_PENDING", is_primary=True,
                                    next_action="Retry queue")],
                        conversation.conversation_id)
    attempt = db.get(OutreachAttempt, conversation.attempt_id)
    status = (attempt.outcome_status if attempt else None) or OutcomeStatus.UNREACHABLE
    calls.close_conversation(db, None, conversation.conversation_id, status,
                             summary=DROPPED_SUMMARY, next_action="Retry queue")
