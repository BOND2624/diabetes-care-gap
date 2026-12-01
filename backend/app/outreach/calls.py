"""Attempts, conversations and transcript lines."""

from collections.abc import Sequence
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import stamp, utc_now
from app.core.errors import ApiError, not_found
from app.core.redaction import redact
from app.outreach.call_gates import has_open_target_gap
from app.outreach.enums import CallResult, OutcomeStatus, SafetyFlag, WorkflowStatus
from app.outreach.models import (
    CallOutcome,
    Campaign,
    CampaignMember,
    Conversation,
    ConversationTurn,
    OutreachAttempt,
    Patient,
)
from app.outreach.worklist import SAFETY_REASON, create_escalation_once

WORKFLOW_AFTER_OUTCOME = {
    OutcomeStatus.COMPLETED: WorkflowStatus.CLOSED,
    OutcomeStatus.REFUSED: WorkflowStatus.CLOSED,
    OutcomeStatus.APPOINTMENT_SCHEDULED: WorkflowStatus.PAUSED,
    OutcomeStatus.CALLBACK_REQUESTED: WorkflowStatus.PAUSED,
    OutcomeStatus.ESCALATED: WorkflowStatus.PAUSED,
    # Stays in the calling list: the call gates hold it for VERIFICATION_LOCK_HOURS first, and
    # max attempts still caps how often it can happen.
    OutcomeStatus.VERIFICATION_FAILED: WorkflowStatus.OPEN,
    OutcomeStatus.UNREACHABLE: WorkflowStatus.OPEN,
}
# Outcomes that stop the calls until a person has acted on them (whatever the status says).
HOLDING_OUTCOME_CODES = ("WRONG_NUMBER",)


def get_attempt(db: Session, attempt_id: str) -> OutreachAttempt:
    attempt = db.get(OutreachAttempt, attempt_id)
    if attempt is None:
        raise not_found("Outreach attempt")
    return attempt


def get_conversation(db: Session, conversation_id: str) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise not_found("Conversation")
    return conversation


def _member_for_attempt(db: Session, attempt: OutreachAttempt) -> CampaignMember:
    member = db.get(CampaignMember, attempt.campaign_member_id)
    if member is None:
        raise not_found("Campaign member")
    return member


def create_attempt(db: Session, actor_id: str | None, campaign_member_id: str) -> OutreachAttempt:
    if db.get(CampaignMember, campaign_member_id) is None:
        raise not_found("Campaign member")
    attempt = OutreachAttempt(campaign_member_id=campaign_member_id, dialed_at=utc_now())
    stamp(attempt, actor_id)
    db.add(attempt)
    db.flush()
    return attempt


def apply_outcome_to_member(
    db: Session, actor_id: str | None, attempt: OutreachAttempt, status: OutcomeStatus
) -> None:
    member = _member_for_attempt(db, attempt)
    member.member_status = status.value
    member.workflow_status = WORKFLOW_AFTER_OUTCOME[status]
    held = db.scalar(
        select(CallOutcome.call_outcome_id).where(
            CallOutcome.attempt_id == attempt.attempt_id,
            CallOutcome.outcome_code.in_(HOLDING_OUTCOME_CODES),
        )
    )
    if held is not None:
        # A wrong number is not dialed again: a person confirms the number, then resumes.
        member.workflow_status = WorkflowStatus.PAUSED
    elif status is OutcomeStatus.APPOINTMENT_SCHEDULED:
        # One visit was booked; if another care gap of this campaign is still open, the
        # patient stays in the calling list and the next call is about that gap (the booked
        # gap is "appointment pending" now, so it is not raised again).
        campaign = db.get(Campaign, member.campaign_id)
        if campaign is not None and has_open_target_gap(db, campaign, member):
            member.workflow_status = WorkflowStatus.OPEN
    stamp(member, actor_id)


def update_attempt(
    db: Session,
    actor_id: str | None,
    attempt_id: str,
    call_result: CallResult | None,
    outcome_status: OutcomeStatus | None,
) -> OutreachAttempt:
    attempt = get_attempt(db, attempt_id)
    if call_result is not None:
        attempt.call_result = call_result
    if outcome_status is not None:
        attempt.outcome_status = outcome_status
        apply_outcome_to_member(db, actor_id, attempt, outcome_status)
    stamp(attempt, actor_id)
    return attempt


def list_attempts(
    db: Session, campaign_id: str | None, patient_id: str | None, page: int, page_size: int
) -> tuple[Sequence[tuple[OutreachAttempt, str | None, str | None]], int]:
    """Each attempt with its headline outcome code and conversation, when it has them."""
    query = (
        select(OutreachAttempt, CallOutcome.outcome_code, Conversation.conversation_id)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
        .outerjoin(
            CallOutcome,
            (CallOutcome.attempt_id == OutreachAttempt.attempt_id) & CallOutcome.is_primary,
        )
        .outerjoin(Conversation, Conversation.attempt_id == OutreachAttempt.attempt_id)
    )
    if campaign_id is not None:
        query = query.where(CampaignMember.campaign_id == campaign_id)
    if patient_id is not None:
        query = query.where(CampaignMember.patient_id == patient_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(OutreachAttempt.dialed_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return [(row[0], row[1], row[2]) for row in rows], total


def list_conversations(
    db: Session, campaign_id: str | None, patient_id: str | None, page: int, page_size: int
) -> tuple[Sequence[Conversation], int]:
    """Newest first, for the Conversation screen. The transcript comes from get_conversation."""
    query = (
        select(Conversation)
        .join(OutreachAttempt, OutreachAttempt.attempt_id == Conversation.attempt_id)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
    )
    if campaign_id is not None:
        query = query.where(CampaignMember.campaign_id == campaign_id)
    if patient_id is not None:
        query = query.where(CampaignMember.patient_id == patient_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Conversation.started_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return rows.all(), total


def open_conversation(db: Session, actor_id: str | None, attempt_id: str) -> Conversation:
    attempt = get_attempt(db, attempt_id)
    existing = db.scalar(select(Conversation).where(Conversation.attempt_id == attempt_id))
    if existing is not None:
        raise ApiError(409, "conversation_exists", "This call already has a conversation")
    attempt.call_result = CallResult.CONNECTED
    stamp(attempt, actor_id)
    conversation = Conversation(attempt_id=attempt_id, started_at=utc_now())
    stamp(conversation, actor_id)
    db.add(conversation)
    db.flush()
    return conversation


def mark_verified(db: Session, actor_id: str | None, conversation_id: str) -> None:
    conversation = get_conversation(db, conversation_id)
    conversation.verification_passed_at = utc_now()
    stamp(conversation, actor_id)


def verify_identity(
    db: Session,
    actor_id: str | None,
    conversation_id: str,
    date_of_birth: date,
    zip_code: str,
) -> bool:
    conversation = get_conversation(db, conversation_id)
    attempt = get_attempt(db, conversation.attempt_id)
    member = _member_for_attempt(db, attempt)
    patient = db.get(Patient, member.patient_id)
    matches = (
        patient is not None
        and patient.date_of_birth == date_of_birth
        and patient.zip_code == zip_code
    )
    if matches:
        conversation.verification_passed_at = utc_now()
    else:
        conversation.outcome_status = OutcomeStatus.VERIFICATION_FAILED
    stamp(conversation, actor_id)
    return matches


def add_turn(
    db: Session,
    actor_id: str | None,
    conversation_id: str,
    patient_utterance: str | None,
    agent_utterance: str | None,
    safety_flag: SafetyFlag = SafetyFlag.NONE,
) -> ConversationTurn:
    conversation = get_conversation(db, conversation_id)
    sequence = db.scalar(
        select(func.count())
        .select_from(ConversationTurn)
        .where(ConversationTurn.conversation_id == conversation_id)
    )
    turn = ConversationTurn(
        conversation_id=conversation_id,
        sequence_number=(sequence or 0) + 1,
        patient_utterance=redact(patient_utterance) if patient_utterance else None,
        agent_utterance=agent_utterance,
        safety_flag=safety_flag,
    )
    stamp(turn, actor_id)
    db.add(turn)
    if safety_flag is not SafetyFlag.NONE:
        attempt = get_attempt(db, conversation.attempt_id)
        create_escalation_once(
            db,
            actor_id,
            attempt.campaign_member_id,
            SAFETY_REASON[safety_flag],
            conversation_id,
        )
    return turn


def list_turns(db: Session, conversation_id: str) -> Sequence[ConversationTurn]:
    query = (
        select(ConversationTurn)
        .where(ConversationTurn.conversation_id == conversation_id)
        .order_by(ConversationTurn.sequence_number)
    )
    return db.scalars(query).all()


def close_conversation(
    db: Session,
    actor_id: str | None,
    conversation_id: str,
    outcome_status: OutcomeStatus,
    summary: str,
    next_action: str,
    ai_avg_latency_ms: int | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    safety_check_passed: bool | None = None,
    tokens_estimated: bool | None = None,
    cached_prompt_tokens: int | None = None,
) -> Conversation:
    conversation = get_conversation(db, conversation_id)
    has_primary = db.scalar(
        select(CallOutcome.call_outcome_id).where(
            CallOutcome.attempt_id == conversation.attempt_id, CallOutcome.is_primary
        )
    )
    # Rule R11: no call ends without a recorded disposition.
    if has_primary is None:
        raise ApiError(409, "no_primary_outcome", "Record a primary outcome before closing")
    conversation.ended_at = utc_now()
    conversation.outcome_status = outcome_status
    conversation.summary = summary
    conversation.next_action = next_action
    conversation.ai_avg_latency_ms = ai_avg_latency_ms
    conversation.prompt_tokens = prompt_tokens
    conversation.completion_tokens = completion_tokens
    conversation.cached_prompt_tokens = cached_prompt_tokens
    conversation.tokens_estimated = tokens_estimated
    conversation.safety_check_passed = safety_check_passed
    stamp(conversation, actor_id)
    update_attempt(db, actor_id, conversation.attempt_id, None, outcome_status)
    return conversation
