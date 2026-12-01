from datetime import date, datetime

from pydantic import BaseModel

from app.api.schemas.common import OrmModel
from app.outreach.enums import CallResult, OutcomeStatus, SafetyFlag


class AttemptCreate(BaseModel):
    campaign_member_id: str


class AttemptUpdate(BaseModel):
    call_result: CallResult | None = None
    outcome_status: OutcomeStatus | None = None


class AttemptOut(OrmModel):
    attempt_id: str
    campaign_member_id: str
    dialed_at: datetime
    call_result: CallResult | None
    outcome_status: OutcomeStatus | None
    primary_outcome_code: str | None = None
    conversation_id: str | None = None


class ConversationCreate(BaseModel):
    attempt_id: str


class VerifyRequest(BaseModel):
    date_of_birth: date
    zip_code: str


class VerifyResult(BaseModel):
    verified: bool


class TurnCreate(BaseModel):
    patient_utterance: str | None = None
    agent_utterance: str | None = None
    safety_flag: SafetyFlag = SafetyFlag.NONE


class TurnOut(OrmModel):
    turn_id: str
    sequence_number: int
    patient_utterance: str | None
    agent_utterance: str | None
    safety_flag: SafetyFlag


class ConversationClose(BaseModel):
    outcome_status: OutcomeStatus
    summary: str
    next_action: str
    ai_avg_latency_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    safety_check_passed: bool | None = None
    tokens_estimated: bool | None = None  # true when the counts are not provider-reported
    cached_prompt_tokens: int | None = None  # of prompt_tokens, served from the prompt cache


class ConversationOut(OrmModel):
    conversation_id: str
    attempt_id: str
    started_at: datetime
    ended_at: datetime | None
    verification_passed_at: datetime | None
    summary: str | None
    outcome_status: OutcomeStatus | None
    next_action: str | None
    ai_avg_latency_ms: int | None
    prompt_tokens: int | None
    completion_tokens: int | None
    cached_prompt_tokens: int | None = None  # of prompt_tokens, served from the prompt cache
    tokens_estimated: bool | None = None
    safety_check_passed: bool | None
    channel: str = "voice"  # "voice" (a call) or "chat" (the Chat screen)
    agent_engine: str | None = None  # "scripted" or "realtime"
    patient_id: str | None = None  # the MRN
    patient_name: str | None = None
    campaign_id: str | None = None
    campaign_name: str | None = None


class OutcomeCreate(BaseModel):
    outcome_code: str
    conversation_id: str | None = None
    care_gap_id: str | None = None
    stated_summary: str | None = None
    next_action: str | None = None
    is_primary: bool = False


class OutcomesCreate(BaseModel):
    outcomes: list[OutcomeCreate]


class OutcomeUpdate(BaseModel):
    outcome_code: str | None = None
    next_action: str | None = None
    is_primary: bool | None = None


class OutcomeOut(OrmModel):
    call_outcome_id: str
    attempt_id: str
    conversation_id: str | None
    care_gap_id: str | None
    outcome_code: str
    stated_summary: str | None
    next_action: str | None
    is_primary: bool


class OutcomeWithLabel(OutcomeOut):
    category: str | None = None
    label: str | None = None


class ConversationDetail(ConversationOut):
    turns: list[TurnOut]
    outcomes: list[OutcomeWithLabel]


class CallHistoryEntry(BaseModel):
    attempt_id: str
    dialed_at: datetime
    campaign_id: str
    campaign_name: str
    call_result: CallResult | None
    outcome_status: OutcomeStatus | None
    primary_outcome_code: str | None
    primary_outcome_label: str | None
    conversation_id: str | None
    verified: bool
    summary: str | None
    next_action: str | None
    barriers: list[str]
    escalations: list[str]
