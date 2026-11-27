"""A browser test call: the realtime voice agent, heard and answered through the microphone.

Standalone on purpose: the person testing plays a made-up patient (first name, date of birth, care
item), and the agent runs exactly as on a real call (prompt, code-checked tools, safety monitor,
greeting and conduct gates, the end-of-call self-check), but nothing is written to the database. Its
appointment book is in memory, so booking, a taken slot or a change of mind can all be tried
freely. Once the call works well, the same session can be pointed at the app's records (campaign
member, slots, worklist, conversations) the way the Chat's RealtimeEngine already does.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4

from app.conversation.live.realtime_engine import CARE_GAP_BY_CODE, _next_action
from app.telephony.contract import MediaChannel
from app.voice_agent.call_record import CallRecord
from app.voice_agent.config import AgentSettings
from app.voice_agent.domain import (
    AppointmentSlot,
    CallingHours,
    CareGap,
    ConsentStatus,
    ContactPreference,
    Disposition,
    Patient,
    TimeOfDay,
)
from app.voice_agent.guardrails import ResponsePolicy, SafetyGuard
from app.voice_agent.prompt import build_opening_line, build_system_prompt
from app.voice_agent.realtime import protocol
from app.voice_agent.realtime.connection import RealtimeConnector, azure_realtime_connector
from app.voice_agent.realtime.session import RealtimeAgentSession
from app.voice_agent.safety_messages import SafetyMessages
from app.voice_agent.safety_monitor import SafetyMonitor
from app.voice_agent.scheduling import SlotUnavailableError
from app.voice_agent.summary import build_call_summary
from app.voice_agent.tools import TOOL_DEFINITIONS, CallToolkit
from app.voice_agent.zones import as_zone

TEST_DAYS = 10  # working days of test slots, from tomorrow
TEST_TIMES = (time(9), time(11), time(14), time(16))
CALLBACK_HOURS = (8, 21)  # weekdays, like the agent's calendar


@dataclass(frozen=True)
class TestPatient:
    first_name: str
    date_of_birth: date
    care_gap_code: str  # A1c, Eye, KED or PCP

    @property
    def care_gap(self) -> CareGap:
        return CARE_GAP_BY_CODE[self.care_gap_code]


class TestAppointmentBook:
    """The agent's appointment book for a test call: a few slots a day, in memory, at the clinic."""

    def __init__(self, care_gap: CareGap, zone: str, location: str, today: date) -> None:
        self._slots: dict[str, AppointmentSlot] = {}
        self._booked: set[str] = set()
        day, made = today, 0
        while made < TEST_DAYS:
            day += timedelta(days=1)
            if day.weekday() >= 5:
                continue
            made += 1
            for start in TEST_TIMES:
                starts = datetime.combine(day, start, as_zone(zone)).astimezone(UTC)
                slot = AppointmentSlot(f"test-{uuid4().hex[:8]}", care_gap, starts, location)
                self._slots[slot.slot_id] = slot

    def find_slots(
        self,
        care_gap: CareGap,
        *,
        now: datetime,
        time_of_day: TimeOfDay = TimeOfDay.ANY,
        limit: int | None = None,
        zone: str | None = None,
        through: date | None = None,
    ) -> list[AppointmentSlot]:
        free = sorted(
            (
                s
                for s in self._slots.values()
                if s.slot_id not in self._booked and s.starts_at > now
            ),
            key=lambda slot: slot.starts_at,
        )
        return free[:limit] if limit else free

    def book(
        self, slot_id: str, patient_token: str, call_id: str, now: datetime
    ) -> AppointmentSlot:
        if slot_id not in self._slots or slot_id in self._booked:
            raise SlotUnavailableError(slot_id)
        self._booked.add(slot_id)
        return self._slots[slot_id]

    def release(self, slot_id: str, patient_token: str, call_id: str) -> None:
        self._booked.discard(slot_id)

    def existing_appointment(self) -> AppointmentSlot | None:
        return None


@dataclass
class BrowserCall:
    session: RealtimeAgentSession
    record: CallRecord
    toolkit: CallToolkit
    patient: TestPatient
    zone: str


ConnectorFactory = Callable[[AgentSettings], RealtimeConnector]
_connector_factory: ConnectorFactory | None = None


def use_connector_factory(factory: ConnectorFactory | None) -> None:
    """Tests plug in a stand-in realtime model here."""
    global _connector_factory
    _connector_factory = factory


def is_available(settings: AgentSettings) -> bool:
    return _connector_factory is not None or settings.realtime.is_configured


def build_call(
    patient: TestPatient,
    channel: MediaChannel,
    settings: AgentSettings,
    clock: Callable[[], datetime] | None = None,
) -> BrowserCall:
    clock = clock or (lambda: datetime.now(UTC))
    zone = settings.timezone
    now = clock()
    record = CallRecord()
    call_id = f"browser-{uuid4().hex[:12]}"
    book = TestAppointmentBook(
        patient.care_gap, zone, settings.organization_name, now.astimezone(as_zone(zone)).date()
    )
    messages = SafetyMessages(settings.emergency_number, settings.care_team_phone)
    agent_patient = Patient(
        patient_token=call_id,
        first_name=patient.first_name,
        date_of_birth=patient.date_of_birth,
        phone_number="0000000000",
        timezone=zone,
        preferred_language="en",
        contact_preference=ContactPreference.PHONE,
        consent_status=ConsentStatus.GRANTED,
        in_diabetes_program=True,
        care_gaps=[patient.care_gap],
    )
    hours = CallingHours(CALLBACK_HOURS[0], CALLBACK_HOURS[1], zone, True)
    toolkit = CallToolkit(
        agent_patient,
        patient.care_gap,
        record,
        book,
        settings.care_team_phone,
        call_id=call_id,
        clock=clock,
        callback_hours=hours,
        clinic=settings.clinic,
        messages=messages,
        shows_buttons=False,
        organization_name=settings.organization_name,
    )
    prompt = build_system_prompt(
        agent_name=settings.agent_name,
        organization_name=settings.organization_name,
        care_team_phone=settings.care_team_phone,
        emergency_number=settings.emergency_number,
        patient_first_name=patient.first_name,
        now=now.astimezone(as_zone(zone)),
    )
    connector = (
        _connector_factory(settings)
        if _connector_factory
        else azure_realtime_connector(settings.realtime)
    )
    session = RealtimeAgentSession(
        channel=channel,
        record=record,
        toolkit=toolkit,
        monitor=SafetyMonitor(record, SafetyGuard(), ResponsePolicy(), messages),
        connector=connector,
        session_config=protocol.session_update(
            instructions=prompt,
            tools=TOOL_DEFINITIONS,
            modality=channel.modality,
            audio_format=channel.audio_format,
            voice=settings.realtime,
        ),
        opening_line=build_opening_line(
            agent_name=settings.agent_name,
            organization_name=settings.organization_name,
            patient_first_name=patient.first_name,
        ),
        messages=messages,
        max_call_seconds=settings.max_call_seconds,
    )
    return BrowserCall(session, record, toolkit, patient, zone)


def summary(call: BrowserCall) -> dict:
    """What the call came to, for the page (nothing is saved)."""
    record = call.record
    disposition = record.disposition or (
        Disposition.ESCALATED if record.escalations else Disposition.INCOMPLETE
    )
    return {
        "verified": record.identity_verified,
        "outcome": disposition.value,
        "appointment": record.appointment.spoken(call.zone) if record.appointment else None,
        "callback": (
            record.callback.callback_at.astimezone(as_zone(call.zone)).strftime("%A %d %B, %H:%M")
            if record.callback
            else None
        ),
        "escalations": [escalation.reason.value for escalation in record.escalations],
        "barriers": [barrier.value for barrier in record.barriers],
        "safety_interventions": list(record.safety_interventions),
        "summary": build_call_summary(
            care_gap=call.patient.care_gap,
            answered=True,
            identity_verified=record.identity_verified,
            disposition=disposition,
            barriers=record.barriers,
            escalations=record.escalations,
            appointment=record.appointment,
            next_action=_next_action(disposition, record),
            callback=record.callback,
        ),
    }
