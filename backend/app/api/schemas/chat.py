from datetime import date, datetime, time

from pydantic import BaseModel, Field

from app.api.schemas.common import UtcDateTime
from app.conversation.live.service import MAX_MESSAGE_LENGTH
from app.outreach.enums import (
    AppointmentStatus,
    CareGapStatus,
    OutcomeStatus,
    SafetyFlag,
    WorkflowStatus,
    WorklistItemType,
    WorklistStatus,
)


class ChatThreadRow(BaseModel):
    """One patient of the campaign: their thread on the Chat screen."""

    campaign_member_id: str
    patient_id: str  # the MRN
    patient_name: str
    member_status: str
    workflow_status: WorkflowStatus
    conversation_count: int
    last_outcome: str | None
    open_worklist_items: int
    live_conversation_id: str | None
    can_chat: bool
    why_not: str | None  # message when can_chat is false


class ChatTurnOut(BaseModel):
    sequence_number: int
    patient_utterance: str | None
    agent_utterance: str | None
    safety_flag: SafetyFlag


class ChatOutcomeOut(BaseModel):
    outcome_code: str
    label: str
    category: str
    is_primary: bool
    stated_summary: str | None
    next_action: str | None


class ChatConversationOut(BaseModel):
    conversation_id: str
    channel: str
    agent_engine: str | None
    started_at: datetime
    ended_at: datetime | None
    verified: bool
    outcome_status: OutcomeStatus | None
    summary: str | None
    next_action: str | None
    live: bool
    turns: list[ChatTurnOut]
    outcomes: list[ChatOutcomeOut]


class ChatChoiceOut(BaseModel):
    """A button under the agent's latest line. Choosing it sends `value` as the patient's
    message, so it goes through the same agent as a typed answer."""

    label: str  # e.g. "21 Nov: 3 slots", "2:00 PM", "Confirm Booking"
    value: str  # e.g. "21 November", "2:00 PM", "Yes, confirm the booking"
    kind: str  # date, time, confirm, call_date, call_time


class ChatWorklistItemOut(BaseModel):
    worklist_item_id: str
    reference: str  # WL-1A2B3C4D
    item_type: WorklistItemType
    status: WorklistStatus
    reason: str
    callback_at: UtcDateTime | None
    source_conversation_id: str | None
    updated_at: datetime
    assigned_to_name: str | None = None
    assigned_role: str | None = None
    concern_label: str | None = None


class ChatAppointmentOut(BaseModel):
    appointment_id: str
    appointment_start: UtcDateTime
    status: AppointmentStatus
    confirmation_id: str
    booked_in_conversation_id: str | None = None


class ChatCareGapOut(BaseModel):
    care_gap_id: str
    care_gap_code: str
    status: CareGapStatus
    due_date: date | None


class ChatPatientOut(BaseModel):
    patient_id: str
    full_name: str
    first_name: str
    date_of_birth: date  # shown so the person playing the patient can pass the identity check
    zip_code: str
    preferred_language: str
    voice_consent: bool
    calling_window_start: time | None
    calling_window_end: time | None


class ChatThreadOut(BaseModel):
    campaign_member_id: str
    campaign_id: str
    campaign_name: str
    campaign_status: str
    member_status: str
    workflow_status: WorkflowStatus
    patient: ChatPatientOut
    can_chat: bool
    why_not: str | None
    timing_notes: list[str]  # what would stop a scheduled call now (a chat goes ahead anyway)
    agent_engine: str  # the engine a new conversation would use (or the live one uses)
    live_conversation_id: str | None
    waiting_for_person: bool
    conversations: list[ChatConversationOut]
    worklist: list[ChatWorklistItemOut]
    appointments: list[ChatAppointmentOut]
    care_gaps: list[ChatCareGapOut]
    choices: list[ChatChoiceOut] = []  # buttons under the live conversation's latest line


class ChatMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class ChatReplyOut(BaseModel):
    """What the agent said to this message, and the thread as it now stands everywhere."""

    conversation_id: str
    replies: list[str]
    notices: list[str]
    ended: bool
    waiting_for_person: bool
    choices: list[ChatChoiceOut] = []  # buttons under this reply (dates, times, confirm)
    thread: ChatThreadOut
