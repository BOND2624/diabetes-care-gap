from datetime import date, time

from pydantic import BaseModel

from app.api.schemas.common import OrmModel, UtcDateTime
from app.outreach.enums import AppointmentStatus, SlotStatus, VisitMode


class SlotOut(OrmModel):
    """A slot as the screens see it. One hospital: no clinic name or provider is shown (they
    stay stored on the slot for later use)."""

    slot_id: str
    appointment_date: date
    start_time: time
    end_time: time
    service: str  # the care gap's own slots this one belongs to, e.g. eye_exam
    service_label: str | None = None  # e.g. "Retinal examination"
    slot_status: SlotStatus
    # For a booked slot: whose visit it is (MRN) and who booked it ("voice_agent" or "staff").
    patient_id: str | None = None
    booked_by: str | None = None
    care_gap_code: str | None = None  # which test or visit was booked (e.g. A1c)


class AgentCallbackOut(BaseModel):
    """A callback booked in the agent's calendar (an open callback worklist item)."""

    worklist_item_id: str
    patient_id: str | None  # the MRN
    patient_name: str | None
    reason: str
    callback_at: UtcDateTime


class AgentHourOut(BaseModel):
    hour: int  # 9 means 09:00-10:00, clinic time
    calls: int  # calls the agent already placed in this hour
    callbacks: list[AgentCallbackOut]
    used: int  # calls + callbacks
    free: int  # what is left of the hour's limit


class AgentDayOut(BaseModel):
    day: date
    hours: list[AgentHourOut]


class AgentCalendarOut(BaseModel):
    """The voice agent's calling calendar for one week (Monday to Friday)."""

    calls_per_hour: int
    hours: list[int]
    days: list[AgentDayOut]


class SlotCreate(BaseModel):
    appointment_date: date
    start_time: time
    end_time: time
    service: str
    # Optional: one hospital for now, so these default to it and are never shown.
    provider_name: str = "Dr. Chen"
    location: str = "Northside Primary Care, 45 Oak Avenue"


class AppointmentCreate(BaseModel):
    campaign_member_id: str
    care_gap_id: str
    slot_id: str
    visit_mode: VisitMode = VisitMode.IN_PERSON
    conversation_id: str | None = None


class AppointmentUpdate(BaseModel):
    status: AppointmentStatus


class AppointmentOut(OrmModel):
    appointment_id: str
    campaign_member_id: str
    care_gap_id: str
    slot_id: str
    appointment_start: UtcDateTime
    visit_mode: VisitMode
    status: AppointmentStatus
    confirmation_id: str
    booked_in_conversation_id: str | None  # set when the voice agent booked it during a call
    reminder_sent_at: UtcDateTime | None = None  # the day-before reminder, once it has gone out
    reminder_channel: str | None = None  # sms or voice
    patient_id: str | None = None  # the MRN
    patient_name: str | None = None
    campaign_id: str | None = None
    campaign_name: str | None = None
    care_gap_code: str | None = None


class ScheduledCallOut(BaseModel):
    """One outreach call or callback in the Call Schedule (when the agent talks to the patient,
    not when the patient visits the clinic)."""

    campaign_member_id: str
    patient_id: str | None  # the MRN
    patient_name: str | None
    campaign_id: str | None
    campaign_name: str | None
    scheduled_at: UtcDateTime
    # initial_outreach, scheduled_callback, rescheduled_call, follow_up_call
    call_type: str
    # scheduled, ready, in_progress, completed, cancelled, missed
    status: str
    worklist_item_id: str | None = None
    conversation_id: str | None = None
    reason: str | None = None


class AgentSlotOut(BaseModel):
    """One 10-minute slot of the agent's day: free, or the call it holds."""

    starts_at: UtcDateTime
    free: bool
    calls: list[ScheduledCallOut]


class AgentDayScheduleOut(BaseModel):
    day: date
    slot_minutes: int  # 15: the agent makes one call per slot
    slots: list[AgentSlotOut]


class DateAvailabilityOut(BaseModel):
    date: date
    available_slot_count: int


class NextDatesOut(BaseModel):
    """The next days with a free slot for a care gap, each with how many are free."""

    care_gap_code: str
    dates: list[DateAvailabilityOut]
