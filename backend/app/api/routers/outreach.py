from collections.abc import Sequence

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import AdminOnly, CanViewConversations, DbSession, Paging
from app.api.schemas.common import Page
from app.api.schemas.outreach import (
    AttemptCreate,
    AttemptOut,
    AttemptUpdate,
    ConversationClose,
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    OutcomeOut,
    OutcomesCreate,
    OutcomeUpdate,
    OutcomeWithLabel,
    TurnCreate,
    TurnOut,
    VerifyRequest,
    VerifyResult,
)
from app.core.errors import ApiError
from app.outreach import calls, outcomes
from app.outreach.enums import OutcomeCategory
from app.outreach.models import (
    CallOutcome,
    CallOutcomeCode,
    CampaignMember,
    Conversation,
    OutreachAttempt,
)
from app.outreach.outcomes import NewOutcome
from app.reporting.context import attempt_members, member_context

# Reading calls is for everyone who views conversations. Writing a call record by hand (an attempt,
# its outcomes, turns, the identity check, closing it) is Admin only: the voice agent writes these
# itself, and a person must not be able to make up a call that never happened.
router = APIRouter(tags=["outreach"])


def _present_conversations(db: Session, rows: Sequence[Conversation]) -> list[ConversationOut]:
    """Adds the patient and campaign, so the Conversations list can show who was called."""
    members = attempt_members(db, (row.attempt_id for row in rows))
    context = member_context(db, members.values())
    presented = []
    for row in rows:
        member = context.get(members.get(row.attempt_id, ""))
        presented.append(
            ConversationOut.model_validate(row).model_copy(
                update={
                    "patient_id": member.patient_id if member else None,
                    "patient_name": member.patient_name if member else None,
                    "campaign_id": member.campaign_id if member else None,
                    "campaign_name": member.campaign_name if member else None,
                }
            )
        )
    return presented


def _labelled(db: Session, rows: Sequence[CallOutcome]) -> list[OutcomeWithLabel]:
    codes = {
        code.outcome_code: code
        for code in db.scalars(
            select(CallOutcomeCode).where(
                CallOutcomeCode.outcome_code.in_({row.outcome_code for row in rows})
            )
        )
    }
    return [
        OutcomeWithLabel(
            **OutcomeOut.model_validate(row).model_dump(),
            category=codes[row.outcome_code].category.value if row.outcome_code in codes else None,
            label=codes[row.outcome_code].label if row.outcome_code in codes else None,
        )
        for row in rows
    ]


@router.get("/outreach-attempts")
def list_attempts(
    db: DbSession,
    _: CanViewConversations,
    paging: Paging,
    campaign_id: str | None = None,
    patient_id: str | None = None,
) -> Page[AttemptOut]:
    rows, total = calls.list_attempts(db, campaign_id, patient_id, paging.page, paging.page_size)
    items = [
        AttemptOut.model_validate(attempt).model_copy(
            update={"primary_outcome_code": code, "conversation_id": conversation_id}
        )
        for attempt, code, conversation_id in rows
    ]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("/outreach-attempts", status_code=201)
def create_attempt(body: AttemptCreate, db: DbSession, principal: AdminOnly) -> AttemptOut:
    attempt = calls.create_attempt(db, principal.user_id, body.campaign_member_id)
    return AttemptOut.model_validate(attempt)


@router.patch("/outreach-attempts/{attempt_id}")
def update_attempt(
    attempt_id: str, body: AttemptUpdate, db: DbSession, principal: AdminOnly
) -> AttemptOut:
    attempt = calls.update_attempt(
        db, principal.user_id, attempt_id, body.call_result, body.outcome_status
    )
    return AttemptOut.model_validate(attempt)


@router.post("/outreach-attempts/{attempt_id}/outcomes", status_code=201)
def record_outcomes(
    attempt_id: str, body: OutcomesCreate, db: DbSession, principal: AdminOnly
) -> list[OutcomeOut]:
    conversation_ids = {outcome.conversation_id for outcome in body.outcomes}
    if len(conversation_ids) > 1:
        raise ApiError(422, "mixed_conversations", "Send outcomes for one conversation at a time")
    new_outcomes = [
        NewOutcome(
            outcome_code=outcome.outcome_code,
            care_gap_id=outcome.care_gap_id,
            stated_summary=outcome.stated_summary,
            next_action=outcome.next_action,
            is_primary=outcome.is_primary,
        )
        for outcome in body.outcomes
    ]
    conversation_id = next(iter(conversation_ids), None)
    rows = outcomes.record_outcomes(
        db, principal.user_id, attempt_id, new_outcomes, conversation_id
    )
    return [OutcomeOut.model_validate(row) for row in rows]


@router.patch("/call-outcomes/{outcome_id}")
def update_outcome(
    outcome_id: str, body: OutcomeUpdate, db: DbSession, principal: AdminOnly
) -> OutcomeOut:
    row = outcomes.update_outcome(
        db, principal.user_id, outcome_id, body.outcome_code, body.next_action, body.is_primary
    )
    return OutcomeOut.model_validate(row)


@router.get("/call-outcomes")
def list_outcomes(
    db: DbSession,
    _: CanViewConversations,
    paging: Paging,
    campaign_id: str | None = None,
    category: OutcomeCategory | None = None,
    code: str | None = None,
) -> list[OutcomeOut]:
    query = (
        select(CallOutcome)
        .join(CallOutcomeCode, CallOutcomeCode.outcome_code == CallOutcome.outcome_code)
        .join(OutreachAttempt, OutreachAttempt.attempt_id == CallOutcome.attempt_id)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
    )
    if campaign_id is not None:
        query = query.where(CampaignMember.campaign_id == campaign_id)
    if category is not None:
        query = query.where(CallOutcomeCode.category == category)
    if code is not None:
        query = query.where(CallOutcome.outcome_code == code)
    rows = db.scalars(query.offset((paging.page - 1) * paging.page_size).limit(paging.page_size))
    return [OutcomeOut.model_validate(row) for row in rows]


@router.get("/conversations")
def list_conversations(
    db: DbSession,
    _: CanViewConversations,
    paging: Paging,
    campaign_id: str | None = None,
    patient_id: str | None = None,
) -> Page[ConversationOut]:
    rows, total = calls.list_conversations(
        db, campaign_id, patient_id, paging.page, paging.page_size
    )
    items = _present_conversations(db, rows)
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("/conversations", status_code=201)
def open_conversation(
    body: ConversationCreate, db: DbSession, principal: AdminOnly
) -> ConversationOut:
    row = calls.open_conversation(db, principal.user_id, body.attempt_id)
    return ConversationOut.model_validate(row)


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: str, db: DbSession, _: CanViewConversations
) -> ConversationDetail:
    conversation = calls.get_conversation(db, conversation_id)
    return ConversationDetail(
        **_present_conversations(db, [conversation])[0].model_dump(),
        turns=[TurnOut.model_validate(turn) for turn in calls.list_turns(db, conversation_id)],
        outcomes=_labelled(db, outcomes.outcomes_for_attempt(db, conversation.attempt_id)),
    )


@router.post("/conversations/{conversation_id}/verify")
def verify(
    conversation_id: str, body: VerifyRequest, db: DbSession, principal: AdminOnly
) -> VerifyResult:
    verified = calls.verify_identity(
        db, principal.user_id, conversation_id, body.date_of_birth, body.zip_code
    )
    return VerifyResult(verified=verified)


@router.post("/conversations/{conversation_id}/turns", status_code=201)
def add_turn(
    conversation_id: str, body: TurnCreate, db: DbSession, principal: AdminOnly
) -> TurnOut:
    turn = calls.add_turn(
        db,
        principal.user_id,
        conversation_id,
        body.patient_utterance,
        body.agent_utterance,
        body.safety_flag,
    )
    db.flush()
    return TurnOut.model_validate(turn)


@router.patch("/conversations/{conversation_id}/close")
def close_conversation(
    conversation_id: str, body: ConversationClose, db: DbSession, principal: AdminOnly
) -> ConversationOut:
    row = calls.close_conversation(db, principal.user_id, conversation_id, **body.model_dump())
    return ConversationOut.model_validate(row)
