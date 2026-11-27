"""The Chat screen: talk to the voice agent as a campaign's patient, one thread per patient.

Every conversation here is a real call in the system's records (channel "chat"): it goes through
the same agent, campaign rules, recorder, worklist and booking code as the agent's phone calls,
and each message is saved as it happens, so the Worklist, Conversations, Appointments, Patients
and Dashboard screens show it straight away.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.identity import Principal
from app.access.roles import require_permission
from app.api.dependencies import CanRunCampaigns, DbSession
from app.api.routers.worklist import reference
from app.api.schemas.chat import (
    ChatAppointmentOut,
    ChatCareGapOut,
    ChatChoiceOut,
    ChatConversationOut,
    ChatMessageIn,
    ChatOutcomeOut,
    ChatPatientOut,
    ChatReplyOut,
    ChatThreadOut,
    ChatThreadRow,
    ChatTurnOut,
    ChatWorklistItemOut,
)
from app.conversation.adapters.contracts import Choice
from app.conversation.live import service as live
from app.conversation.live.engines import Exchange
from app.core.errors import ApiError
from app.outreach.assignment import RULES, concern_of
from app.outreach.campaigns import get_campaign
from app.outreach.enums import WorklistStatus
from app.outreach.models import CampaignMember, Conversation, OutreachAttempt, WorklistItem
from app.reporting.chat_threads import ThreadView, list_threads, thread_view

router = APIRouter(prefix="/chat", tags=["chat"])

# One patient's thread: whoever runs campaigns, or whoever works the Worklist (narrowed per
# patient by _check_may_chat). The campaign-wide patient list stays with campaign planners.
CanChat = Annotated[Principal, Depends(require_permission("run_campaigns", "claim_worklist"))]


def _check_may_chat(db: Session, principal: Principal, member_id: str) -> None:
    """Open Chat from the Worklist: people working the Worklist continue the conversation with
    a patient they have an open item for. A coordinator (manage_worklist) may for any patient
    with an open item; others only when an open item is assigned to them."""
    if principal.can("run_campaigns"):
        return
    if db.get(CampaignMember, member_id) is None:
        from app.core.errors import not_found

        raise not_found("Campaign member")
    query = select(WorklistItem.worklist_item_id).where(
        WorklistItem.campaign_member_id == member_id,
        WorklistItem.status != WorklistStatus.RESOLVED,
    )
    if not principal.can("manage_worklist"):
        query = query.where(WorklistItem.claimed_by == principal.user_id)
    if db.scalar(query.limit(1)) is None:
        raise ApiError(
            403,
            "forbidden",
            "You can chat with a patient only while you have an open Worklist item for them",
        )


def _why_not(reason: str | None) -> str | None:
    return live.BLOCK_MESSAGES.get(reason, reason) if reason else None


def _choice(choice: Choice) -> ChatChoiceOut:
    return ChatChoiceOut(label=choice.label, value=choice.value, kind=choice.kind)


def _present(db: Session, view: ThreadView) -> ChatThreadOut:
    patient = view.patient
    return ChatThreadOut(
        campaign_member_id=view.member.campaign_member_id,
        campaign_id=view.campaign.campaign_id,
        campaign_name=view.campaign.campaign_name,
        campaign_status=view.campaign.status.value,
        member_status=view.member.member_status,
        workflow_status=view.member.workflow_status,
        patient=ChatPatientOut(
            patient_id=patient.patient_id,
            full_name=patient.full_name,
            first_name=patient.first_name,
            date_of_birth=patient.date_of_birth,
            zip_code=patient.zip_code,
            preferred_language=patient.preferred_language,
            calling_window_start=patient.calling_window_start,
            calling_window_end=patient.calling_window_end,
        ),
        can_chat=view.live_conversation_id is not None or view.block_reason is None,
        why_not=_why_not(view.block_reason),
        timing_notes=view.timing_notes,
        agent_engine=view.agent_engine or live.engine_name(),
        live_conversation_id=view.live_conversation_id,
        waiting_for_person=view.waiting_for_person,
        conversations=[
            ChatConversationOut(
                conversation_id=item.conversation.conversation_id,
                channel=item.conversation.channel,
                agent_engine=item.conversation.agent_engine,
                started_at=item.conversation.started_at,
                ended_at=item.conversation.ended_at,
                verified=item.conversation.verification_passed_at is not None,
                outcome_status=item.conversation.outcome_status,
                summary=item.conversation.summary,
                next_action=item.conversation.next_action,
                live=item.conversation.conversation_id == view.live_conversation_id,
                turns=[
                    ChatTurnOut(
                        sequence_number=turn.sequence_number,
                        patient_utterance=turn.patient_utterance,
                        agent_utterance=turn.agent_utterance or None,
                        safety_flag=turn.safety_flag,
                    )
                    for turn in item.turns
                ],
                outcomes=[
                    ChatOutcomeOut(
                        outcome_code=outcome.outcome_code,
                        label=code.label if code else outcome.outcome_code,
                        category=code.category.value if code else "",
                        is_primary=outcome.is_primary,
                        stated_summary=outcome.stated_summary,
                        next_action=outcome.next_action,
                    )
                    for outcome, code in item.outcomes
                ],
            )
            for item in view.conversations
        ],
        worklist=[
            ChatWorklistItemOut(
                worklist_item_id=item.worklist_item_id,
                reference=reference(item.worklist_item_id),
                item_type=item.item_type,
                status=item.status,
                reason=item.reason,
                callback_at=item.callback_at,
                source_conversation_id=item.source_conversation_id,
                updated_at=item.updated_at,
                assigned_to_name=view.user_names.get(item.claimed_by or ""),
                assigned_role=item.assigned_role,
                concern_label=RULES[concern_of(db, item)].label,
            )
            for item in view.worklist
        ],
        appointments=[
            ChatAppointmentOut(
                appointment_id=appointment.appointment_id,
                appointment_start=appointment.appointment_start,
                status=appointment.status,
                confirmation_id=appointment.confirmation_id,
                booked_in_conversation_id=appointment.booked_in_conversation_id,
            )
            for appointment, _slot in view.appointments
        ],
        choices=[_choice(choice) for choice in view.choices],
        care_gaps=[
            ChatCareGapOut(
                care_gap_id=gap.care_gap_id,
                care_gap_code=gap.care_gap_code,
                status=gap.status,
                due_date=gap.due_date,
            )
            for gap in view.care_gaps
        ],
    )


def _reply(
    db: DbSession, conversation_id: str, member_id: str, exchange: Exchange, handover: bool
) -> ChatReplyOut:
    db.flush()
    return ChatReplyOut(
        conversation_id=conversation_id,
        replies=exchange.replies,
        notices=exchange.notices,
        ended=exchange.ended,
        waiting_for_person=exchange.waiting_for_person,
        choices=[_choice(choice) for choice in exchange.choices],
        thread=_present(db, thread_view(db, member_id, handover)),
    )


def _handover(
    db: Session, principal: Principal, member_id: str, worklist_item_id: str | None
) -> bool:
    """Opened from the patient's open Worklist item (Open Chat): the person handling it continues
    the conversation, so the open item does not hold it back. People who only work the Worklist
    are always here through such an item (_check_may_chat)."""
    if not principal.can("run_campaigns"):
        return True
    if not worklist_item_id:
        return False
    item = db.get(WorklistItem, worklist_item_id)
    return (
        item is not None
        and item.campaign_member_id == member_id
        and item.status is not WorklistStatus.RESOLVED
    )


def _member_of(db: DbSession, conversation_id: str) -> str:
    conversation = db.get(Conversation, conversation_id)
    attempt = db.get(OutreachAttempt, conversation.attempt_id) if conversation else None
    if attempt is None:
        from app.core.errors import not_found

        raise not_found("Conversation")
    return attempt.campaign_member_id


@router.get("/threads")
def list_chat_threads(campaign_id: str, db: DbSession, _: CanRunCampaigns) -> list[ChatThreadRow]:
    """The campaign's eligible patients, each with their thread's state."""
    get_campaign(db, campaign_id)
    return [
        ChatThreadRow(
            campaign_member_id=row.member.campaign_member_id,
            patient_id=row.patient.patient_id,
            patient_name=row.patient.full_name,
            member_status=row.member.member_status,
            workflow_status=row.member.workflow_status,
            conversation_count=row.conversation_count,
            last_outcome=row.last_outcome,
            open_worklist_items=row.open_items,
            live_conversation_id=row.live_conversation_id,
            can_chat=row.live_conversation_id is not None or row.block_reason is None,
            why_not=_why_not(row.block_reason),
        )
        for row in list_threads(db, campaign_id)
    ]


@router.get("/threads/{campaign_member_id}")
def get_chat_thread(
    campaign_member_id: str, db: DbSession, principal: CanChat, worklist_item_id: str | None = None
) -> ChatThreadOut:
    """`worklist_item_id`: opened from that open Worklist item (Open Chat)."""
    _check_may_chat(db, principal, campaign_member_id)
    handover = _handover(db, principal, campaign_member_id, worklist_item_id)
    return _present(db, thread_view(db, campaign_member_id, handover))


@router.post("/threads/{campaign_member_id}/conversations", status_code=201)
def start_conversation(
    campaign_member_id: str, db: DbSession, principal: CanChat, worklist_item_id: str | None = None
) -> ChatReplyOut:
    """Starts a conversation (the agent speaks first), or continues the one in progress. From an
    open Worklist item (`worklist_item_id`) it starts although the item holds the patient's calls,
    and the item stays open for the person to resolve."""
    _check_may_chat(db, principal, campaign_member_id)
    handover = _handover(db, principal, campaign_member_id, worklist_item_id)
    conversation_id, exchange, _ = live.start(
        db, principal.user_id, campaign_member_id, handover=handover
    )
    return _reply(db, conversation_id, campaign_member_id, exchange, handover)


@router.post("/conversations/{conversation_id}/messages")
def send_message(
    conversation_id: str,
    body: ChatMessageIn,
    db: DbSession,
    principal: CanChat,
    worklist_item_id: str | None = None,
) -> ChatReplyOut:
    """What the patient says; returns the agent's reply once it has finished its turn."""
    member_id = _member_of(db, conversation_id)
    _check_may_chat(db, principal, member_id)
    exchange = live.say(db, principal.user_id, conversation_id, body.text)
    handover = _handover(db, principal, member_id, worklist_item_id)
    return _reply(db, conversation_id, member_id, exchange, handover)


@router.post("/conversations/{conversation_id}/end")
def end_conversation(
    conversation_id: str, db: DbSession, principal: CanChat, worklist_item_id: str | None = None
) -> ChatReplyOut:
    """The patient hangs up. The conversation is closed and saved like the end of a call."""
    member_id = _member_of(db, conversation_id)
    _check_may_chat(db, principal, member_id)
    exchange = live.end(db, principal.user_id, conversation_id)
    handover = _handover(db, principal, member_id, worklist_item_id)
    return _reply(db, conversation_id, member_id, exchange, handover)
