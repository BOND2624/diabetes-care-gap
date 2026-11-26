"""The Patient call page: a conversation with the voice agent, typed turn by turn.

A person picks a running campaign and one of its eligible patients, then plays the patient. Each
message is answered by replaying the conversation so far through the same agent the calls use
(identity check, purpose, questions, barriers, slots, read-back, safety), in preview: nothing is
saved and booking only checks the slot is free. When the call ends, it is run once more for real
and saved exactly like a phone call: the attempt, conversation, turns, outcomes, appointment,
worklist item and audit.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.providers import get_model_client
from app.conversation.adapters.contracts import SlotTaken
from app.conversation.adapters.database_scheduler import DatabaseScheduler
from app.conversation.orchestrator import handle_turn, start_call
from app.conversation.state import CallState, CallStep, PatientContext
from app.conversation.tools import CallTools
from app.conversation.worker import _target_gap, run_simulated_conversation
from app.core.errors import ApiError
from app.outreach import calls
from app.outreach.campaigns import get_campaign
from app.outreach.enums import CampaignStatus, EligibilityStatus, SlotStatus, WorkflowStatus
from app.outreach.models import AppointmentSlot, CampaignMember, Conversation, Patient
from app.outreach.pack import load_pack

MAX_LINES = 40  # a call that long is not going anywhere


class PreviewScheduler(DatabaseScheduler):
    """Offers the real free slots, but booking only checks the slot is still free."""

    def __init__(self, db: Session, campaign_member_id: str, care_gap_id: str, dates) -> None:  # noqa: ANN001
        super().__init__(db, campaign_member_id, care_gap_id, "", dates)
        self._preview_db = db

    def book(self, slot_id: str, patient_token: str) -> str:
        slot = self._preview_db.get(AppointmentSlot, slot_id)
        if slot is None or slot.slot_status is not SlotStatus.AVAILABLE:
            raise SlotTaken
        return "PREVIEW"


@dataclass
class CallTarget:
    member: CampaignMember
    patient: Patient
    gap_id: str
    gap_code: str


def callable_patients(db: Session, campaign_id: str) -> list[tuple[CampaignMember, Patient]]:
    """The campaign's eligible patients who can still be called about an open care gap."""
    campaign = get_campaign(db, campaign_id)
    rows = db.execute(
        select(CampaignMember, Patient)
        .join(Patient, Patient.patient_id == CampaignMember.patient_id)
        .where(
            CampaignMember.campaign_id == campaign.campaign_id,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            CampaignMember.workflow_status != WorkflowStatus.CLOSED,
        )
        .order_by(Patient.patient_id)
    ).all()
    return [
        (member, patient)
        for member, patient in rows
        if _target_gap(db, campaign.campaign_id, patient.patient_id) is not None
    ]


def _target(db: Session, campaign_id: str, patient_id: str) -> CallTarget:
    campaign = get_campaign(db, campaign_id)
    if campaign.status is not CampaignStatus.RUNNING:
        raise ApiError(409, "campaign_not_running", "Choose a running campaign")
    member = db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.patient_id == patient_id,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
        )
    )
    patient = db.get(Patient, patient_id)
    if member is None or patient is None:
        raise ApiError(404, "not_a_member", "This patient is not eligible in this campaign")
    gap = _target_gap(db, campaign_id, patient_id)
    if gap is None:
        raise ApiError(409, "no_open_care_gap", "This patient has no open care gap to call about")
    return CallTarget(member, patient, gap.care_gap_id, gap.care_gap_code)


def _check_lines(lines: list[str]) -> list[str]:
    if len(lines) > MAX_LINES:
        raise ApiError(422, "call_too_long", f"A call can have at most {MAX_LINES} replies")
    return [line.strip() for line in lines]


def preview(db: Session, campaign_id: str, patient_id: str, lines: list[str]) -> CallState:
    """The conversation so far: the agent's greeting and its answer to every patient line."""
    target = _target(db, campaign_id, patient_id)
    campaign = get_campaign(db, campaign_id)
    state = CallState(
        patient=PatientContext(
            patient_token=target.patient.patient_id,
            first_name=target.patient.first_name,
            date_of_birth=target.patient.date_of_birth,
            zip_code=target.patient.zip_code,
            language=target.patient.preferred_language,
            care_gap_code=target.gap_code,
            care_gap_id=target.gap_id,
        )
    )
    scheduler = PreviewScheduler(
        db,
        target.member.campaign_member_id,
        target.gap_id,
        (campaign.start_date, campaign.end_date),
    )
    tools = CallTools(model=get_model_client(), scheduler=scheduler, pack=load_pack())
    start_call(state, tools)
    for line in _check_lines(lines):
        if state.step in (CallStep.ENDED, CallStep.AWAITING_HUMAN):
            break
        handle_turn(state, line, tools)
    return state


def finish(db: Session, campaign_id: str, patient_id: str, lines: list[str]) -> Conversation:
    """Saves the call for real, exactly like a phone call the agent made."""
    target = _target(db, campaign_id, patient_id)
    attempt = calls.create_attempt(db, None, target.member.campaign_member_id)
    gap = _target_gap(db, campaign_id, patient_id)
    assert gap is not None  # checked by _target
    # The worker fills {date_of_birth}/{zip_code} in scripted lines: typed braces stay literal.
    typed = tuple(line.replace("{", "{{").replace("}", "}}") for line in _check_lines(lines))
    run_simulated_conversation(db, attempt, target.member, target.patient, gap, load_pack(), typed)
    conversation = db.scalar(
        select(Conversation).where(Conversation.attempt_id == attempt.attempt_id)
    )
    assert conversation is not None
    return conversation
