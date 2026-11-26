"""
Domain models: the shared vocabulary of the whole system.

These are plain data classes. They know nothing about Twilio, FastAPI or
storage, so every other layer can depend on them safely.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo

from app.voice_agent.zones import as_zone


# --------------------------------------------------------------------------- enums
class CareGap(StrEnum):
    HBA1C_TEST = "hba1c_test"
    RETINAL_EXAM = "retinal_exam"
    KIDNEY_SCREENING = "kidney_screening"
    PRIMARY_CARE_FOLLOW_UP = "primary_care_follow_up"


# Patient-friendly wording the agent is allowed to say for each care gap.
CARE_GAP_PLAIN_LANGUAGE: dict[CareGap, str] = {
    CareGap.HBA1C_TEST: "an HbA1c blood test",
    CareGap.RETINAL_EXAM: "a diabetic eye exam",
    CareGap.KIDNEY_SCREENING: "a kidney screening test",
    CareGap.PRIMARY_CARE_FOLLOW_UP: "a follow-up visit with your primary care provider",
}


class ConsentStatus(StrEnum):
    GRANTED = "granted"
    DECLINED = "declined"
    REVOKED = "revoked"      # patient opted out during a call
    UNKNOWN = "unknown"


class ContactPreference(StrEnum):
    PHONE = "phone"
    SMS = "sms"
    EMAIL = "email"


class Barrier(StrEnum):
    TRANSPORTATION = "transportation"
    COST = "cost"
    SCHEDULING = "scheduling"
    MEDICATION_ACCESS = "medication_access"
    HEALTH_LITERACY = "health_literacy"
    LANGUAGE = "language"


class Disposition(StrEnum):
    """Final structured result of one outreach call."""
    COMPLETED = "completed"                      # patient reports the care is already done
    APPOINTMENT_SCHEDULED = "appointment_scheduled"
    CALLBACK_REQUESTED = "callback_requested"
    REFUSED = "refused"
    UNREACHABLE = "unreachable"                  # no answer, busy, or patient not available
    FAILED_VERIFICATION = "failed_verification"  # identity not confirmed or wrong number
    ESCALATED = "escalated"                      # call handed to a human
    SERVICE_FAILURE = "service_failure"          # telephony or system error
    INCOMPLETE = "incomplete"                    # patient hung up before the end


class EscalationReason(StrEnum):
    SAFETY_CONCERN = "safety_concern"                     # a physical emergency: call 911 now
    MENTAL_HEALTH_CRISIS = "mental_health_crisis"         # thoughts of self-harm: 988, and a person now
    CLINICAL_QUESTION = "clinical_question"
    HUMAN_REQUESTED = "human_requested"
    UNRESOLVED_CONVERSATION = "unresolved_conversation"
    LANGUAGE_SUPPORT = "language_support"
    CALLBACK_AFTER_CAMPAIGN = "callback_after_campaign"   # patient asked for a time after the campaign: call by hand
    CALLBACK_OUTSIDE_HOURS = "callback_outside_hours"     # patient insisted on a time outside callback hours
    RECORD_NEEDS_REVIEW = "record_needs_review"           # the end-of-call audit found something inconsistent
    BARRIER_SUPPORT = "barrier_support"                   # a barrier stops the patient: a care navigator helps


class Priority(StrEnum):
    URGENT = "urgent"
    HIGH = "high"
    NORMAL = "normal"


ESCALATION_PRIORITY: dict[EscalationReason, Priority] = {
    EscalationReason.SAFETY_CONCERN: Priority.URGENT,
    EscalationReason.MENTAL_HEALTH_CRISIS: Priority.URGENT,
    EscalationReason.CLINICAL_QUESTION: Priority.HIGH,
    EscalationReason.HUMAN_REQUESTED: Priority.NORMAL,
    EscalationReason.UNRESOLVED_CONVERSATION: Priority.NORMAL,
    EscalationReason.LANGUAGE_SUPPORT: Priority.NORMAL,
    EscalationReason.CALLBACK_AFTER_CAMPAIGN: Priority.NORMAL,
    EscalationReason.CALLBACK_OUTSIDE_HOURS: Priority.NORMAL,
    EscalationReason.RECORD_NEEDS_REVIEW: Priority.HIGH,
    EscalationReason.BARRIER_SUPPORT: Priority.NORMAL,
}


class NextAction(StrEnum):
    VERIFY_COMPLETION_RECORD = "verify_completion_record"
    SEND_APPOINTMENT_REMINDER = "send_appointment_reminder"
    NAVIGATOR_CALLBACK = "navigator_callback"
    RETRY_CALL = "retry_call"
    HUMAN_REVIEW = "human_review"
    UPDATE_CONTACT_DETAILS = "update_contact_details"
    DO_NOT_CONTACT = "do_not_contact"
    CLOSE_OUTREACH = "close_outreach"


class Speaker(StrEnum):
    AGENT = "agent"
    PATIENT = "patient"
    SYSTEM = "system"      # notes from the code (e.g. a reply blocked before the patient heard it); never spoken


class QuestionKey(StrEnum):
    """The short, non-diagnostic questionnaire. Each answer is stored as a normalized value (yes / no /
    morning / ...) plus the patient's own words, which the code checked against the transcript."""
    AWARE_CARE_DUE = "aware_care_due"
    REASON_NOT_DONE = "reason_not_done"          # why it hasn't been done (forgot / busy / a barrier ...)
    PREFERRED_TIME_OF_DAY = "preferred_time_of_day"
    NEEDS_REMINDER = "needs_reminder"


class TimeOfDay(StrEnum):
    MORNING = "morning"
    AFTERNOON = "afternoon"
    ANY = "any"


# --------------------------------------------------------------------------- calling hours
HOURS_IN_DAY = 24
SATURDAY = 5                            # datetime.weekday(): Monday = 0 ... Saturday = 5, Sunday = 6


def is_weekend(moment: datetime) -> bool:
    return moment.weekday() >= SATURDAY


@dataclass(frozen=True)
class CallingHours:
    """A daily window of allowed hours (calling hours, or callback hours). The values always come from
    CampaignSettings, so the defaults live in ONE place."""
    start_hour: int
    end_hour: int
    timezone: str
    skip_weekends: bool

    def allows(self, moment: datetime) -> bool:
        local = moment.astimezone(as_zone(self.timezone))
        if self.skip_weekends and is_weekend(local):
            return False
        return self.start_hour <= local.hour < self.end_hour

    def describe(self) -> str:
        days = "weekdays" if self.skip_weekends else "every day"
        return f"{self.start_hour:02d}:00-{self.end_hour:02d}:00 {self.timezone}, {days}"

    def spoken(self) -> str:
        """For the agent to say: 'between 8 AM and 8 PM, any day'."""
        def hour(h: int) -> str:
            return "midnight" if h in (0, 24) else "noon" if h == 12 else f"{h % 12} {'AM' if h < 12 else 'PM'}"
        return f"between {hour(self.start_hour)} and {hour(self.end_hour)}, "                f"{'Monday to Friday' if self.skip_weekends else 'any day'}"


# --------------------------------------------------------------------------- patient


@dataclass(frozen=True)
class ExistingAppointment:
    care_gap: CareGap
    scheduled_for: datetime


@dataclass
class Patient:
    patient_token: str                 # tokenized identifier, never a real MRN
    first_name: str
    date_of_birth: date
    phone_number: str                  # synthetic contact endpoint
    timezone: str
    preferred_language: str
    contact_preference: ContactPreference
    consent_status: ConsentStatus
    in_diabetes_program: bool
    care_gaps: list[CareGap]
    prior_outreach_attempts: int = 0
    existing_appointments: list[ExistingAppointment] = field(default_factory=list)

    @property
    def masked_phone(self) -> str:
        return f"***{self.phone_number[-4:]}"


# --------------------------------------------------------------------------- scheduling
@dataclass(frozen=True)
class AppointmentSlot:
    slot_id: str
    care_gap: CareGap
    starts_at: datetime
    location: str

    def local_start(self, zone: str | None = None) -> datetime:
        """The start time on the clock of the call (a slot stored in another timezone is converted)."""
        return self.starts_at.astimezone(as_zone(zone)) if zone else self.starts_at

    def spoken(self, zone: str | None = None) -> str:
        """'Monday, November 23rd at 9 in the morning at Northside Primary Care, 45 Oak Avenue'."""
        return f"{spoken_moment(self.local_start(zone))} at {self.location}"


def _ordinal(day: int) -> str:
    if 11 <= day <= 13:
        return f"{day}th"
    return f"{day}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th') }"


def spoken_time(moment: datetime) -> str:
    """A time the way people say it: '9 in the morning', '2:30 in the afternoon', 'noon'."""
    if moment.hour == 12 and moment.minute == 0:
        return "noon"
    hour = moment.hour % 12 or 12
    clock = f"{hour}:{moment:%M}" if moment.minute else str(hour)
    part = "in the morning" if moment.hour < 12 else "in the afternoon" if moment.hour < 17 else "in the evening"
    return f"{clock} {part}"


def availability_words(count: int) -> str:
    """How full a day is, the way a person says it, instead of a number of slots."""
    if count >= 10:
        return "plenty of times"
    if count >= 5:
        return "some times"
    if count >= 2:
        return "a few times"
    return "just one time left"


def spread_out(items: list, wanted: int = 3) -> list:
    """Up to `wanted` items spread across the list (first, middle, last): a morning, a midday and an
    afternoon time, rather than the first three of the day."""
    if len(items) <= wanted:
        return list(items)
    step = (len(items) - 1) / (wanted - 1)
    return [items[round(i * step)] for i in range(wanted)]


def spoken_moment(moment: datetime) -> str:
    """A day and time the way people say it: 'Monday, November 23rd at 9 in the morning'."""
    return f"{moment:%A, %B} {_ordinal(moment.day)} at {spoken_time(moment)}"


# --------------------------------------------------------------------------- conversation
@dataclass(frozen=True)
class TranscriptEntry:
    speaker: Speaker
    text: str


@dataclass(frozen=True)
class Escalation:
    reason: EscalationReason
    detail: str


@dataclass(frozen=True)
class BarrierNote:
    """A barrier the patient stated, with their own (redacted) words."""
    barrier: Barrier
    patient_words: str = ""


@dataclass(frozen=True)
class CallbackRequest:
    """The patient asked to be called back. `callback_at` is the concrete time we will call."""
    preferred_time: str          # the patient's words, e.g. "tomorrow at 5 pm"
    callback_at: datetime
    resolved_by: str             # "agent_iso" | "parsed_text" | "default_next_day"
    reason: str = ""
    outside_callback_hours: bool = False   # patient insisted on a time we don't call at: care team arranges it


# --------------------------------------------------------------------------- results
@dataclass
class EscalationTicket:
    ticket_id: str
    patient_token: str
    reason: EscalationReason
    priority: Priority
    detail: str
    created_at: datetime
    care_gap: CareGap | None = None
    call_id: str | None = None


@dataclass
class CallOutcome:
    call_id: str
    patient_token: str
    care_gap: CareGap
    telephony_provider: str
    disposition: Disposition
    next_action: NextAction
    summary: str
    started_at: datetime
    ended_at: datetime
    answered: bool
    identity_verified: bool
    barrier_notes: list[BarrierNote] = field(default_factory=list)
    escalations: list[Escalation] = field(default_factory=list)
    answers: dict[str, str] = field(default_factory=dict)            # QuestionKey -> normalized answer
    answer_words: dict[str, str] = field(default_factory=dict)       # QuestionKey -> the patient's own words
    appointment: AppointmentSlot | None = None
    callback: CallbackRequest | None = None
    transcript: list[TranscriptEntry] = field(default_factory=list)
    tools_called: list[str] = field(default_factory=list)
    safety_interventions: list[str] = field(default_factory=list)   # times code had to override the model
    average_response_ms: float | None = None
    token_usage: dict[str, int] = field(default_factory=dict)

    @property
    def barriers(self) -> list[Barrier]:
        return [note.barrier for note in self.barrier_notes]


# --------------------------------------------------------------------------- campaigns
class CampaignStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"


class EnrollmentStatus(StrEnum):
    """Where one patient stands within a campaign."""
    PENDING = "pending"                  # not called yet
    RETRY = "retry"                      # will be called again at next_call_at
    CALLBACK = "callback"                # patient asked to be called at next_call_at
    BOOKED = "booked"
    COMPLETED_ELSEWHERE = "completed_elsewhere"
    DECLINED = "declined"
    DO_NOT_CONTACT = "do_not_contact"
    ESCALATED = "escalated"              # handed to the human team; automated calls stop
    WRONG_CONTACT = "wrong_contact"
    EXCLUDED = "excluded"                # became ineligible during the campaign
    EXHAUSTED = "exhausted"              # too many failed attempts or callbacks
    DEFERRED = "deferred"                # asked for a time far after the campaign ends
    NOT_REACHED = "not_reached"          # campaign ended before we got through


OPEN_ENROLLMENT_STATUSES = frozenset({EnrollmentStatus.PENDING, EnrollmentStatus.RETRY, EnrollmentStatus.CALLBACK})


class RunMode(StrEnum):
    DEMO = "demo"            # virtual clock: a week of calls runs in minutes
    REALTIME = "realtime"    # real clock: each call is placed when its time actually arrives


MAX_CALLBACK_GRACE_DAYS = 14      # sanity limit for the setting below


@dataclass(frozen=True)
class CampaignSettings:
    run_mode: str = RunMode.DEMO.value
    days: int = 5
    daily_call_limit: int = 4             # automatic calls per day (patient-requested callbacks may exceed it)
    window_start_hour: int = 9            # CALLING HOURS for every patient in this campaign, in `timezone`
    window_end_hour: int = 18
    skip_weekends: bool = True
    timezone: str = "America/New_York"
    max_failed_attempts: int = 3          # no answer / not verified / dropped, before giving up
    max_callbacks: int = 3                # how many times a patient may ask to be called back
    retry_gap_hours: int = 24             # wait before retrying an unreached patient (e.g. 2 for a one-day test)
    callback_grace_days: int = 2          # a callback up to this many days after the planned end extends the
                                          # campaign; later ones go to the care team's worklist (0 = never extend)
    callback_start_hour: int = 8          # CALLBACK HOURS: when a patient-requested callback may happen. Wider
    callback_end_hour: int = 20           # than calling hours on purpose (the patient chose the time)
    callbacks_on_weekends: bool = True
    redial_after_hours: int = 2           # a dropped call, or a call that hit the end of calling hours, is
                                          # tried again this many hours later (same day if possible)
    slots_per_day: int = 3                # appointment slots generated per care gap per working day

    @property
    def is_realtime(self) -> bool:
        return self.run_mode == RunMode.REALTIME.value

    def calling_hours(self) -> CallingHours:
        return CallingHours(self.window_start_hour, self.window_end_hour, self.timezone, self.skip_weekends)

    def problems(self) -> list[str]:
        """Why these settings can't run (empty = fine). Used by the API and the CLI alike."""
        problems = []
        if self.run_mode not in {mode.value for mode in RunMode}:
            problems.append("run_mode must be 'demo' or 'realtime'")
        try:
            ZoneInfo(self.timezone)
        except (KeyError, ValueError):
            problems.append(f"Unknown timezone '{self.timezone}' (use e.g. Asia/Kolkata)")
        if not 0 <= self.window_start_hour < self.window_end_hour <= HOURS_IN_DAY:
            problems.append(f"Calling hours must satisfy 0 <= start < end <= {HOURS_IN_DAY}")
        if not 0 <= self.callback_start_hour < self.callback_end_hour <= HOURS_IN_DAY:
            problems.append(f"Callback hours must satisfy 0 <= start < end <= {HOURS_IN_DAY}")
        if not 0 <= self.callback_grace_days <= MAX_CALLBACK_GRACE_DAYS:
            problems.append(f"callback_grace_days must be between 0 and {MAX_CALLBACK_GRACE_DAYS}")
        for name in ("days", "daily_call_limit", "max_failed_attempts", "retry_gap_hours", "redial_after_hours"):
            if getattr(self, name) < 1:
                problems.append(f"{name} must be at least 1")
        return problems

    @property
    def retries_on_a_later_day(self) -> bool:
        """A retry gap of a day or more: retries never happen on the same day (and one automatic call per
        patient per day). A shorter gap (e.g. a one-day test) allows same-day retries."""
        return self.retry_gap_hours >= HOURS_IN_DAY

    def callback_hours(self) -> CallingHours:
        return CallingHours(self.callback_start_hour, self.callback_end_hour, self.timezone,
                            not self.callbacks_on_weekends)


@dataclass
class Campaign:
    campaign_id: int | None
    name: str
    status: CampaignStatus
    starts_at: datetime
    ends_at: datetime
    clock_at: datetime                    # the campaign's own (virtual) "now"
    settings: CampaignSettings
    created_at: datetime
    completed_at: datetime | None = None
    completion_reason: str | None = None
    summary: dict | None = None


@dataclass
class Enrollment:
    campaign_id: int
    patient_token: str
    status: EnrollmentStatus
    next_call_at: datetime | None
    attempts: int = 0
    failed_attempts: int = 0
    callbacks_used: int = 0
    is_callback: bool = False
    last_disposition: str | None = None
    last_attempt_at: datetime | None = None
    note: str | None = None


@dataclass
class CallAttempt:
    attempt_id: int | None
    campaign_id: int
    patient_token: str
    attempt_no: int
    kind: str                             # "first_call" | "retry" | "callback"
    scheduled_at: datetime | None
    started_at: datetime
    ended_at: datetime | None = None
    call_id: str | None = None
    disposition: str | None = None
    decision: str | None = None
    next_call_at: datetime | None = None
