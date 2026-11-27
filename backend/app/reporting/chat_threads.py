"""Read side of the Chat screen: each campaign member's thread, straight from the shared tables.

A thread is one patient in one campaign. Its conversations are that member's conversations (chat
and call alike), and its side panel shows what the rest of the system now holds for the patient:
campaign status, worklist items, appointments, consent and care gaps. Nothing is copied: it is
the same data the Conversations, Worklist, Appointments and Patients screens read.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.live import service as live
from app.outreach import calls
from app.outreach.enums import EligibilityStatus, WorklistStatus
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CallOutcome,
    CallOutcomeCode,
    Campaign,
    CampaignMember,
    Conversation,
    OutreachAttempt,
    Patient,
    PatientCareGap,
    WorklistItem,
)
from app.reporting.context import user_names


@dataclass
class ThreadRow:
    member: CampaignMember
    patient: Patient
    conversation_count: int
    last_outcome: str | None
    open_items: int
    live_conversation_id: str | None
    block_reason: str | None


@dataclass
class ConversationView:
    conversation: Conversation
    turns: list
    outcomes: list[tuple[CallOutcome, CallOutcomeCode | None]]


@dataclass
class ThreadView:
    member: CampaignMember
    campaign: Campaign
    patient: Patient
    conversations: list[ConversationView]
    worklist: list[WorklistItem]
    appointments: list[tuple[Appointment, AppointmentSlot | None]]
    care_gaps: list[PatientCareGap]
    live_conversation_id: str | None
    waiting_for_person: bool
    agent_engine: str | None
    block_reason: str | None
    timing_notes: list[str] = field(default_factory=list)
    choices: list = field(default_factory=list)  # buttons under the live agent line
    user_names: dict[str, str] = field(default_factory=dict)  # who worklist items went to


def _conversations(db: Session, member_ids: Sequence[str]) -> list[Conversation]:
    return list(
        db.scalars(
            select(Conversation)
            .join(OutreachAttempt, OutreachAttempt.attempt_id == Conversation.attempt_id)
            .where(OutreachAttempt.campaign_member_id.in_(member_ids))
            .order_by(Conversation.started_at)
        )
    )


def list_threads(db: Session, campaign_id: str) -> list[ThreadRow]:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        return []
    rows = db.execute(
        select(CampaignMember, Patient)
        .join(Patient, Patient.patient_id == CampaignMember.patient_id)
        .where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
        )
        .order_by(Patient.patient_id)
    ).all()
    member_ids = [member.campaign_member_id for member, _ in rows]
    by_member: dict[str, list[Conversation]] = {}
    attempts = dict(
        db.execute(
            select(OutreachAttempt.attempt_id, OutreachAttempt.campaign_member_id).where(
                OutreachAttempt.campaign_member_id.in_(member_ids)
            )
        ).all()
    )
    for conversation in _conversations(db, member_ids):
        by_member.setdefault(attempts[conversation.attempt_id], []).append(conversation)
    open_counts: dict[str, int] = {}
    for item in db.scalars(
        select(WorklistItem).where(
            WorklistItem.campaign_member_id.in_(member_ids),
            WorklistItem.status != WorklistStatus.RESOLVED,
        )
    ):
        open_counts[item.campaign_member_id] = open_counts.get(item.campaign_member_id, 0) + 1
    threads = []
    for member, patient in rows:
        conversations = by_member.get(member.campaign_member_id, [])
        last = conversations[-1] if conversations else None
        running = live.live_call_for_member(member.campaign_member_id)
        threads.append(
            ThreadRow(
                member=member,
                patient=patient,
                conversation_count=len(conversations),
                last_outcome=last.outcome_status.value if last and last.outcome_status else None,
                open_items=open_counts.get(member.campaign_member_id, 0),
                live_conversation_id=running.context.conversation_id if running else None,
                block_reason=None if running else live.block_reason(db, campaign, member),
            )
        )
    return threads


def thread_view(db: Session, campaign_member_id: str, handover: bool = False) -> ThreadView:
    """`handover`: opened from the patient's open Worklist item (see live.block_reason)."""
    member, campaign, patient = live.load_member(db, campaign_member_id)
    running = live.live_call_for_member(campaign_member_id)
    if running is None:
        live.close_orphans(db, campaign_member_id)
    conversations = []
    for conversation in _conversations(db, [campaign_member_id]):
        outcomes = db.execute(
            select(CallOutcome, CallOutcomeCode)
            .outerjoin(CallOutcomeCode, CallOutcomeCode.outcome_code == CallOutcome.outcome_code)
            .where(CallOutcome.attempt_id == conversation.attempt_id)
        ).all()
        conversations.append(
            ConversationView(
                conversation,
                list(calls.list_turns(db, conversation.conversation_id)),
                [(row[0], row[1]) for row in outcomes],
            )
        )
    worklist = list(
        db.scalars(
            select(WorklistItem)
            .where(WorklistItem.campaign_member_id == campaign_member_id)
            .order_by(WorklistItem.updated_at.desc())
        )
    )
    booked = db.execute(
        select(Appointment, AppointmentSlot)
        .outerjoin(AppointmentSlot, AppointmentSlot.slot_id == Appointment.slot_id)
        .where(Appointment.campaign_member_id == campaign_member_id)
        .order_by(Appointment.appointment_start)
    ).all()
    gaps = list(
        db.scalars(select(PatientCareGap).where(PatientCareGap.patient_id == patient.patient_id))
    )
    return ThreadView(
        member=member,
        campaign=campaign,
        patient=patient,
        conversations=conversations,
        worklist=worklist,
        appointments=[(row[0], row[1]) for row in booked],
        care_gaps=gaps,
        live_conversation_id=running.context.conversation_id if running else None,
        waiting_for_person=bool(running and running.waiting_for_person),
        agent_engine=running.engine.name if running else None,
        block_reason=None if running else live.block_reason(db, campaign, member, handover),
        timing_notes=[] if running else live.timing_notes(db, campaign, member),
        choices=list(running.choices) if running else [],
        user_names=user_names(db, [item.claimed_by for item in worklist]),
    )
