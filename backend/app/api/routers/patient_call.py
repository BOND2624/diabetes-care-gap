"""The Patient call page: talk to the voice agent as the patient, then save the call."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.dependencies import CanRunCampaigns, DbSession
from app.conversation import live_call
from app.conversation.state import CallStep

router = APIRouter(prefix="/patient-call", tags=["patient call"])


class CallablePatientOut(BaseModel):
    patient_id: str  # the MRN
    full_name: str


class CallRequest(BaseModel):
    campaign_id: str
    patient_id: str
    # What the patient has said so far, in order (the page keeps it and sends it each time).
    lines: list[str] = Field(default_factory=list, max_length=live_call.MAX_LINES)


class TurnOut(BaseModel):
    speaker: str  # "agent" or "patient"
    text: str


class SlotChoiceOut(BaseModel):
    """A time the agent offered: the button shows `text`; tapping it says `reply`."""

    text: str
    reply: str


class PreviewOut(BaseModel):
    turns: list[TurnOut]
    step: str
    ended: bool  # the agent finished the call (or handed it to a person)
    verified: bool
    slot_choices: list[SlotChoiceOut]
    outcome_status: str | None = None
    next_action: str = ""


class FinishOut(BaseModel):
    conversation_id: str
    outcome_status: str | None
    summary: str | None


ORDINALS = ("the first one", "the second one", "the third one")


@router.get("/patients")
def list_patients(campaign_id: str, db: DbSession, _: CanRunCampaigns) -> list[CallablePatientOut]:
    """The campaign's eligible patients with an open care gap: who can be called."""
    return [
        CallablePatientOut(patient_id=patient.patient_id, full_name=patient.full_name)
        for _, patient in live_call.callable_patients(db, campaign_id)
    ]


@router.post("/preview")
def preview(body: CallRequest, db: DbSession, _: CanRunCampaigns) -> PreviewOut:
    """The agent's replies so far. Nothing is saved."""
    state = live_call.preview(db, body.campaign_id, body.patient_id, body.lines)
    turns = []
    for turn in state.turns:
        if turn.patient_utterance is not None:
            turns.append(TurnOut(speaker="patient", text=turn.patient_utterance))
        turns.append(TurnOut(speaker="agent", text=turn.agent_utterance))
    choosing = state.step is CallStep.SLOT_SELECTION
    choices = [
        SlotChoiceOut(text=slot.spoken_text, reply=ORDINALS[index])
        for index, slot in enumerate(state.offered_slots[: len(ORDINALS)])
    ]
    return PreviewOut(
        turns=turns,
        step=state.step.value,
        ended=state.step in (CallStep.ENDED, CallStep.AWAITING_HUMAN),
        verified=state.verified,
        slot_choices=choices if choosing else [],
        outcome_status=state.outcome_status.value if state.outcome_status else None,
        next_action=state.next_action,
    )


@router.post("/finish", status_code=201)
def finish(body: CallRequest, db: DbSession, _: CanRunCampaigns) -> FinishOut:
    """Saves the call like a phone call the agent made: outcomes, booking, worklist, audit."""
    conversation = live_call.finish(db, body.campaign_id, body.patient_id, body.lines)
    return FinishOut(
        conversation_id=conversation.conversation_id,
        outcome_status=conversation.outcome_status.value if conversation.outcome_status else None,
        summary=conversation.summary,
    )
