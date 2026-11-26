from datetime import date

from pydantic import BaseModel

from app.outreach.enums import OutcomeCategory


class DashboardSummary(BaseModel):
    eligible: int
    excluded: int
    calls_made: int
    calls_connected: int
    connect_rate: float
    verified: int
    appointments_booked: int
    open_worklist: int
    gaps_by_type: dict[str, int]


class OutcomeCount(BaseModel):
    outcome_code: str
    category: OutcomeCategory
    label: str
    count: int


class AiPerformance(BaseModel):
    conversations: int
    avg_latency_ms: float | None
    prompt_tokens: int
    completion_tokens: int
    # How many of the counted conversations have estimated, not provider-reported, tokens.
    conversations_with_estimated_tokens: int
    safety_pass_rate: float | None


class DayCount(BaseModel):
    date: date
    calls: int
    connected: int


class SlotCapacity(BaseModel):
    available: int
    reserved: int
    booked: int
