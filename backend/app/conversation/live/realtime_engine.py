"""The realtime voice agent (from the voice-agent project) as a conversation engine.

The agent itself is unchanged: `RealtimeAgentSession` with its prompt, code-checked tools, safety
monitor and end-of-call self-check, talking over a `MediaChannel` (here the chat line). What is
new is how it meets this app's database, which stays the source of truth:

  * slots and bookings: `AppointmentBook` implements the agent's scheduler interface on top of
    appointment_slots / appointments, booking through app.outreach.appointments (the same rules
    and the same rows as a booking made by staff or by the scripted agent);
  * the agent's `CallRecord` is translated into this app's records: paired conversation turns,
    coded call outcomes (barriers, escalations and one headline), worklist items, the patient's
    consent, and a callback in the agent's calendar at the time the patient asked for.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.live import runtime
from app.conversation.live.engines import Exchange, FinalRecord, LiveCallContext
from app.conversation.nodes.identity import CONFIRM_NUMBER
from app.conversation.recorder import CallbackPlan, CallProgress
from app.conversation.state import RecordedOutcome, TurnRecord
from app.core.errors import ApiError
from app.outreach import appointments
from app.outreach.appointments import BookingRequest
from app.outreach.enums import AppointmentStatus, OutcomeStatus, SafetyFlag, SlotStatus, VisitMode
from app.outreach.models import Appointment, AppointmentSlot
from app.telephony.chat import ChatMediaChannel, ChatTurn
from app.telephony.contract import CallClosed, MediaChannel, Modality, PatientText
from app.voice_agent.call_record import CallRecord
from app.voice_agent.clinic import ClinicConfig
from app.voice_agent.config import AgentSettings
from app.voice_agent.domain import (
    AppointmentSlot as AgentSlot,
)
from app.voice_agent.domain import (
    CallingHours,
    CareGap,
    ConsentStatus,
    ContactPreference,
    Disposition,
    EscalationReason,
    NextAction,
    Patient,
    Speaker,
    TimeOfDay,
)
from app.voice_agent.guardrails import ResponsePolicy, SafetyGuard
from app.voice_agent.prompt import build_opening_line, build_system_prompt
from app.voice_agent.realtime import protocol
from app.voice_agent.realtime.connection import RealtimeConnector, azure_realtime_connector
from app.voice_agent.realtime.session import RealtimeAgentSession
from app.voice_agent.record_audit import audit_record
from app.voice_agent.safety_messages import SafetyMessages
from app.voice_agent.safety_monitor import SafetyMonitor
from app.voice_agent.scheduling import AlreadyBookedError, SlotUnavailableError
from app.voice_agent.summary import build_call_summary
from app.voice_agent.tools import TOOL_DEFINITIONS, CallToolkit
from app.voice_agent.zones import as_zone

Clock = Callable[[], datetime]

# This app's care-gap codes and the voice agent's names for the same care items.
CARE_GAP_BY_CODE: dict[str, CareGap] = {
    "A1c": CareGap.HBA1C_TEST,
    "Eye": CareGap.RETINAL_EXAM,
    "KED": CareGap.KIDNEY_SCREENING,
    "PCP": CareGap.PRIMARY_CARE_FOLLOW_UP,
}

# Escalation reasons -> this app's escalation outcome codes (each opens a worklist item).
ESCALATION_CODE: dict[EscalationReason, str] = {
    EscalationReason.SAFETY_CONCERN: "ESCALATE_EMERGENCY",
    EscalationReason.MENTAL_HEALTH_CRISIS: "ESCALATE_CRISIS",
    EscalationReason.CLINICAL_QUESTION: "ESCALATE_NURSE",
    EscalationReason.HUMAN_REQUESTED: "ESCALATE_HUMAN_REQUEST",
    EscalationReason.UNRESOLVED_CONVERSATION: "ESCALATE_CARE_COORDINATOR",
    EscalationReason.BARRIER_SUPPORT: "ESCALATE_CARE_COORDINATOR",
    EscalationReason.LANGUAGE_SUPPORT: "ESCALATE_CARE_COORDINATOR",
    EscalationReason.RECORD_NEEDS_REVIEW: "ESCALATE_RECORD_REVIEW",
    EscalationReason.CALLBACK_AFTER_CAMPAIGN: "ESCALATE_SCHEDULER",
    EscalationReason.CALLBACK_OUTSIDE_HOURS: "ESCALATE_SCHEDULER",
    EscalationReason.VISIT_CHANGE: "ESCALATE_SCHEDULER",
}
# The flag a transcript line gets when the patient's words caused this escalation.
TURN_FLAG: dict[EscalationReason, SafetyFlag] = {
    EscalationReason.SAFETY_CONCERN: SafetyFlag.EMERGENCY,
    EscalationReason.MENTAL_HEALTH_CRISIS: SafetyFlag.EMERGENCY,  # as the scripted agent flags it
    EscalationReason.CLINICAL_QUESTION: SafetyFlag.CLINICAL,
}
# When the call was escalated, the headline follows the most serious reason.
ESCALATED_HEADLINE: list[tuple[EscalationReason, str, str]] = [
    (EscalationReason.SAFETY_CONCERN, "EMERGENCY_911", "Live human joins now"),
    (EscalationReason.MENTAL_HEALTH_CRISIS, "CRISIS_988", "Warm transfer to a live human now"),
    (EscalationReason.CLINICAL_QUESTION, "CLINICAL_ESCALATED", "Nurse to respond today"),
    (EscalationReason.HUMAN_REQUESTED, "TRANSFERRED_HUMAN", "Warm transfer"),
    (EscalationReason.BARRIER_SUPPORT, "HUMAN_CALLBACK_SCHEDULED",
     "Care navigator calls back to help with the barrier"),
    (EscalationReason.VISIT_CHANGE, "HUMAN_CALLBACK_SCHEDULED",
     "Scheduling team calls to cancel or move the visit"),
]
HANDED_TO_PERSON = {
    EscalationReason.SAFETY_CONCERN,
    EscalationReason.MENTAL_HEALTH_CRISIS,
    EscalationReason.CLINICAL_QUESTION,
    EscalationReason.HUMAN_REQUESTED,
}


def agent_care_gap(code: str) -> CareGap:
    try:
        return CARE_GAP_BY_CODE[code]
    except KeyError as error:
        raise ApiError(
            409, "care_gap_not_supported", f"The voice agent cannot call about the {code} care gap"
        ) from error


def callback_hours(db: Session, timezone: str) -> CallingHours:
    """Callbacks go in the agent's calendar: weekdays, inside the Settings calling window."""
    from app.outreach.agent_calendar import calling_hours

    hours = calling_hours(db) or [9, 10, 11, 12, 13, 14, 15, 16]
    return CallingHours(min(hours), max(hours) + 1, timezone, True)


class AppointmentBook:
    """The voice agent's scheduler interface over this app's slots and appointments."""

    def __init__(self, context: LiveCallContext, clinic: ClinicConfig) -> None:
        self._context = context
        self._clinic = clinic
        self.db: Session | None = None  # the session of the request the agent is answering
        self._booked: dict[str, str] = {}  # slot_id -> appointment_id booked in this call

    def _session(self) -> Session:
        if self.db is None:
            raise SlotUnavailableError("No database session is attached to this call")
        return self.db

    def find_slots(
        self, care_gap: CareGap, *, now: datetime, time_of_day: TimeOfDay = TimeOfDay.ANY,
        limit: int | None = None, zone: str | None = None, through: date | None = None,
    ) -> list[AgentSlot]:
        db = self._session()
        service = appointments.service_for_gap_code(db, self._context.care_gap_code)
        if service is None:
            return []
        start, end = self._context.campaign_dates
        earliest = now + timedelta(hours=self._clinic.min_lead_hours)
        # A savepoint: if the slot tables fail, only this lookup is undone, not the whole call.
        with db.begin_nested():
            rows = appointments.list_slots(
                db, None, SlotStatus.AVAILABLE,
                from_date=max(start, appointments.first_bookable_day()),
                to_date=max(end, through) if through else end,
                service=service,
            )
        found = []
        for row in rows:
            slot = self._agent_slot(row, care_gap)
            if slot.starts_at < earliest or not self._matches(slot, time_of_day, zone):
                continue
            found.append(slot)
            if len(found) >= (limit or self._clinic.options_per_offer):
                break
        return found

    def book(self, slot_id: str, patient_token: str, call_id: str, now: datetime) -> AgentSlot:
        db = self._session()
        # One booking per care gap: a change of mind cancels this call's earlier booking first
        # (the agent then calls release() for it, which is a no-op).
        previous = list(self._booked.items())
        for old_slot_id, appointment_id in previous:
            appointments.change_status(db, None, appointment_id, AppointmentStatus.CANCELLED)
            del self._booked[old_slot_id]
        try:
            with db.begin_nested():  # a failed booking undoes only itself
                appointment = appointments.book(db, None, BookingRequest(
                    campaign_member_id=self._context.campaign_member_id,
                    care_gap_id=self._context.care_gap_id,
                    slot_id=slot_id,
                    visit_mode=VisitMode.IN_PERSON,
                    conversation_id=self._context.conversation_id,
                ))
        except ApiError as error:
            for old_slot_id, _ in previous:  # keep what the patient had
                self._rebook(db, old_slot_id)
            if error.code == "duplicate_appointment":
                # Booked meanwhile outside this call (e.g. by staff): not "slot taken", and
                # never booked again.
                raise AlreadyBookedError(self.existing_appointment()) from error
            raise SlotUnavailableError(slot_id) from error
        self._booked[slot_id] = appointment.appointment_id
        row = db.get(AppointmentSlot, slot_id)
        return self._agent_slot(row, agent_care_gap(self._context.care_gap_code))

    def _rebook(self, db: Session, slot_id: str) -> None:
        try:
            appointment = appointments.book(db, None, BookingRequest(
                self._context.campaign_member_id, self._context.care_gap_id, slot_id,
                VisitMode.IN_PERSON, self._context.conversation_id,
            ))
            self._booked[slot_id] = appointment.appointment_id
        except ApiError:
            pass

    def existing_appointment(self) -> AgentSlot | None:
        """An active visit for this care gap booked outside this call (staff, another campaign)."""
        db = self._session()
        booked_here = set(self._booked.values())
        row = db.scalar(
            select(Appointment).where(
                Appointment.care_gap_id == self._context.care_gap_id,
                Appointment.status.in_(appointments.ACTIVE_STATUSES),
            ).order_by(Appointment.appointment_start)
        )
        if row is None or row.appointment_id in booked_here:
            return None
        slot = db.get(AppointmentSlot, row.slot_id)
        return self._agent_slot(slot, agent_care_gap(self._context.care_gap_code)) if slot else None

    def release(self, slot_id: str, patient_token: str, call_id: str) -> None:
        appointment_id = self._booked.pop(slot_id, None)
        if appointment_id is None:
            return
        db = self._session()
        appointment = db.get(Appointment, appointment_id)
        if appointment is not None and appointment.status is AppointmentStatus.BOOKED:
            appointments.change_status(db, None, appointment_id, AppointmentStatus.CANCELLED)

    def _agent_slot(self, row: AppointmentSlot, care_gap: CareGap) -> AgentSlot:
        # Slot times are clinic local time (the server's clock), as everywhere in this app.
        starts = datetime.combine(row.appointment_date, row.start_time).astimezone()
        return AgentSlot(row.slot_id, care_gap, starts.astimezone(UTC), row.location)

    def _matches(self, slot: AgentSlot, time_of_day: TimeOfDay, zone: str | None) -> bool:
        if time_of_day == TimeOfDay.ANY:
            return True
        later = self._clinic.is_afternoon_or_later(slot.local_start(zone).time())
        return later if time_of_day == TimeOfDay.AFTERNOON else not later


class RealtimeEngine:
    name = "realtime"

    def __init__(
        self,
        context: LiveCallContext,
        settings: AgentSettings,
        hours: CallingHours,
        *,
        prior_attempts: int = 0,
        connector: RealtimeConnector | None = None,
        clock: Clock | None = None,
        line: MediaChannel | None = None,
    ) -> None:
        """`line`: an audio line (a Browser call). Without it, the Chat's text line."""
        self._context = context
        self._settings = settings
        self._clock = clock or (lambda: datetime.now(UTC))
        self._care_gap = agent_care_gap(context.care_gap_code)
        self._prior_attempts = prior_attempts
        self.started_at = self._clock()
        self._warned = False
        self.record = CallRecord()
        self.book = AppointmentBook(context, settings.clinic)
        self.line: MediaChannel = line or ChatMediaChannel()
        self.channel = self.line if isinstance(self.line, ChatMediaChannel) else None
        self.turns: list[TurnRecord] = []
        self._seen_lines = 0
        self._seen_escalations = 0
        self._task: asyncio.Task | None = None
        self.hours = hours
        messages = SafetyMessages(settings.emergency_number, settings.care_team_phone)
        patient = Patient(
            patient_token=context.patient_id,
            first_name=context.first_name,
            date_of_birth=context.date_of_birth,
            phone_number=context.phone_number,
            timezone=hours.timezone,
            preferred_language=context.language,
            contact_preference=ContactPreference.PHONE,
            consent_status=ConsentStatus.GRANTED,
            in_diabetes_program=True,
            care_gaps=[self._care_gap],
            prior_outreach_attempts=prior_attempts,
        )
        prompt = build_system_prompt(
            agent_name=settings.agent_name, organization_name=settings.organization_name,
            care_team_phone=settings.care_team_phone, emergency_number=settings.emergency_number,
            patient_first_name=context.first_name,
            now=self._clock().astimezone(as_zone(hours.timezone)),
            voice=self.line.modality == Modality.AUDIO,
        )
        self.toolkit = CallToolkit(
            patient, self._care_gap, self.record, self.book, settings.care_team_phone,
            call_id=context.conversation_id, clock=self._clock, callback_hours=hours,
            clinic=settings.clinic, messages=messages, organization_name=settings.organization_name,
            shows_buttons=self.line.modality == Modality.TEXT,  # a voice call says the days instead
            exact_lines=self.line.modality == Modality.AUDIO,  # a voice call: code says the lines
        )
        self.session = RealtimeAgentSession(
            channel=self.line,
            record=self.record,
            toolkit=self.toolkit,
            monitor=SafetyMonitor(self.record, SafetyGuard(), ResponsePolicy(), messages),
            connector=connector or self._model_connector(settings),
            session_config=protocol.session_update(
                instructions=prompt, tools=TOOL_DEFINITIONS, modality=self.line.modality,
                audio_format=self.line.audio_format, voice=settings.realtime,
            ),
            opening_line=build_opening_line(
                agent_name=settings.agent_name, organization_name=settings.organization_name,
                patient_first_name=context.first_name,
            ),
            messages=messages,
            max_call_seconds=settings.max_call_seconds,
        )

    def _model_connector(self, settings: AgentSettings) -> RealtimeConnector:
        """The Chat talks to the chat model (e.g. gpt-4.1-mini) when one is set up; a voice
        call, or a Chat without one, to the realtime model (e.g. gpt-realtime-mini)."""
        if self.line.modality == Modality.TEXT and settings.chat.is_configured:
            from app.voice_agent.realtime.chat_completions import azure_chat_connector

            return azure_chat_connector(settings.chat)
        return azure_realtime_connector(settings.realtime)

    # ------------------------------------------------------------------ the conversation
    def start(self, db: Session) -> Exchange:
        async def begin() -> ChatTurn:
            self._task = asyncio.create_task(self.session.run())
            timeout = self._settings.reply_timeout_seconds
            return await self.channel.exchange(None, self._task, timeout)

        return self._run(db, begin)

    def patient_says(self, db: Session, text: str) -> Exchange:
        exchange = self._patient_says(db, text)
        # The 10-minute stop is the session's own timer (max_call_seconds). At 7 minutes the
        # person in the chat is told a few minutes are left.
        from app.core.config import get_settings

        settings = get_settings()
        elapsed = (self._clock() - self.started_at).total_seconds()
        if not exchange.ended and not self._warned and elapsed >= settings.call_warning_seconds:
            self._warned = True
            left = max(1, round((settings.max_call_seconds - elapsed) / 60))
            exchange.notices.append(f"About {left} minutes left on this call (10-minute limit).")
        return exchange

    def _patient_says(self, db: Session, text: str) -> Exchange:
        booked_before = self.record.appointment
        exchange = self._run(db, lambda: self.channel.exchange(
            PatientText(text), self._task, self._settings.reply_timeout_seconds))
        if (not exchange.choices and not exchange.ended and self.record.appointment is booked_before
                and self.toolkit.picked_time(text)):
            # The patient chose a time: the agent now asks them to confirm it.
            from app.conversation.nodes.navigation import CHOOSE_AGAIN, CONFIRM

            exchange.choices = [CONFIRM, CHOOSE_AGAIN]
        return exchange

    def hang_up(self, db: Session) -> Exchange:
        if self._task is None or self._task.done():
            self._absorb([])
            return Exchange(ended=True)
        return self._run(db, lambda: self.channel.exchange(
            CallClosed(), self._task, self._settings.reply_timeout_seconds))

    def _run(self, db: Session, make: Callable) -> Exchange:
        escalations_before = list(self.record.escalations)
        self.book.db = db
        try:
            wait = self._settings.reply_timeout_seconds * 2 + 5
            turn: ChatTurn = runtime.run(make(), timeout=wait)
        finally:
            self.book.db = None
        new_reasons = [e.reason for e in self.record.escalations if e not in escalations_before]
        self._absorb(new_reasons)
        notices = list(turn.notices)
        if turn.timed_out and not turn.ended:
            notices.append(
                "The agent did not answer in time. Send your message again or end the chat."
            )
        choices = self.toolkit.take_choices()
        return Exchange(replies=turn.replies, notices=notices, ended=turn.ended,
                        waiting_for_person=turn.transferred, choices=[] if turn.ended else choices)

    def catch_up(self) -> None:
        """A voice call: turn what has been said since the last look into this app's turns."""
        fresh = self.record.escalations[self._seen_escalations:]
        self._seen_escalations = len(self.record.escalations)
        self._absorb([escalation.reason for escalation in fresh])

    def _absorb(self, new_reasons: list[EscalationReason]) -> None:
        """New transcript lines -> this app's turns: a patient line starts a turn, the agent's
        lines until the next patient line are its reply. Notes from the code are not speech."""
        started = len(self.turns)
        for entry in self.record.transcript[self._seen_lines:]:
            if entry.speaker == Speaker.PATIENT:
                self.turns.append(TurnRecord(entry.text, ""))
            elif entry.speaker == Speaker.AGENT:
                if len(self.turns) > started:  # within one exchange: the reply of that turn
                    last = self.turns[-1]
                    last.agent_utterance = f"{last.agent_utterance} {entry.text}".strip()
                else:
                    self.turns.append(TurnRecord(None, entry.text))
        self._seen_lines = len(self.record.transcript)
        flags = [TURN_FLAG[reason] for reason in new_reasons if reason in TURN_FLAG]
        if flags and len(self.turns) > started:
            target = next((t for t in self.turns[started:] if t.patient_utterance), self.turns[-1])
            target.safety_flag = flags[0]

    # ------------------------------------------------------------------ the record
    def progress(self) -> CallProgress:
        return CallProgress(
            turns=self.turns,
            outcomes=self._findings(),
            verified=self.record.identity_verified,
            outcome_status=OutcomeStatus.ESCALATED if self._handed_to_person() else None,
        )

    def _handed_to_person(self) -> bool:
        return any(e.reason in HANDED_TO_PERSON for e in self.record.escalations)

    def _findings(self) -> list[RecordedOutcome]:
        findings = [
            RecordedOutcome(
                f"BARRIER_{note.barrier.value.upper()}",
                links_care_gap=True,
                stated_summary=note.patient_words or note.barrier.value.replace("_", " "),
                next_action="Care navigator to help resolve the barrier",
            )
            for note in self.record.barrier_notes
        ]
        for escalation in self.record.escalations:
            if escalation.reason in (EscalationReason.CALLBACK_OUTSIDE_HOURS,
                                     EscalationReason.CALLBACK_AFTER_CAMPAIGN):
                continue  # arranged as a callback item instead
            findings.append(RecordedOutcome(ESCALATION_CODE[escalation.reason],
                                            stated_summary=escalation.detail))
        return findings

    def final(self, db: Session) -> FinalRecord:
        record = self.record
        problems = audit_record(record)
        if problems:
            record.add_escalation(EscalationReason.RECORD_NEEDS_REVIEW,
                                  "Please check this call: " + "; ".join(problems) + ".")
        if record.disposition is None and _not_the_patient(record):
            # "Am I speaking with Dana?" "No." and the agent forgot report_unable_to_reach: someone
            # else answered: not a dropped call (retried at once), not a wrong number (paused).
            record.disposition = Disposition.UNREACHABLE
        disposition = record.disposition or (
            Disposition.ESCALATED if record.escalations else Disposition.INCOMPLETE)
        headline, status, next_action = self._headline(disposition)
        outcomes = self._findings() + headline
        progress = CallProgress(self.turns, outcomes, record.identity_verified, status, next_action)
        times = record.response_times_ms
        flagged = any(turn.safety_flag is not SafetyFlag.NONE for turn in self.turns)
        metrics = {
            "ai_avg_latency_ms": round(sum(times) / len(times)) if times else None,
            "prompt_tokens": record.token_usage.get("input_tokens"),
            "completion_tokens": record.token_usage.get("output_tokens"),
            "cached_prompt_tokens": record.token_usage.get("cached_input_tokens"),
            "tokens_estimated": False if record.token_usage else None,
            "safety_check_passed": not flagged or status is OutcomeStatus.ESCALATED,
        }
        callback = self._callback(next_action)
        return FinalRecord(progress, self._summary(disposition), metrics, callback)

    def _headline(
        self, disposition: Disposition
    ) -> tuple[list[RecordedOutcome], OutcomeStatus, str]:
        record = self.record

        def one(code: str, status: OutcomeStatus, action: str,
                extra: list[RecordedOutcome] | None = None) -> tuple:
            return [*(extra or []), RecordedOutcome(code, True, next_action=action)], status, action

        if record.do_not_contact:
            return one("DNC", OutcomeStatus.REFUSED, "Suppress on all channels")
        if record.contact_invalid:
            return one("WRONG_NUMBER", OutcomeStatus.UNREACHABLE, CONFIRM_NUMBER,
                       [RecordedOutcome("ESCALATE_DATA_CORRECTION", next_action=CONFIRM_NUMBER)])
        if disposition is Disposition.APPOINTMENT_SCHEDULED and record.appointment:
            # The booking already wrote APPT_BOOKED as the headline.
            return [], OutcomeStatus.APPOINTMENT_SCHEDULED, "Send reminders"
        if disposition is Disposition.APPOINTMENT_SCHEDULED and record.existing_appointment:
            # Already booked outside this call: nothing new was booked, the visit is pending.
            return ([RecordedOutcome("GAP_APPT_PENDING", True, links_care_gap=True,
                                     next_action="Send reminders")],
                    OutcomeStatus.APPOINTMENT_SCHEDULED, "Send reminders")
        if disposition is Disposition.CALLBACK_REQUESTED and record.no_capacity:
            return one("NO_CAPACITY_CALLBACK", OutcomeStatus.CALLBACK_REQUESTED,
                       "Scheduler to call back when a time opens")
        if disposition is Disposition.COMPLETED:
            return one("SELF_REPORT_PENDING_VERIFICATION", OutcomeStatus.COMPLETED,
                       "Retrieve records to verify completion")
        if disposition is Disposition.CALLBACK_REQUESTED:
            return one("CALLBACK_SCHEDULED", OutcomeStatus.CALLBACK_REQUESTED,
                       "Call back at the time the patient asked for")
        if disposition is Disposition.REFUSED:
            return one("DECLINED", OutcomeStatus.REFUSED, "Suppress outreach for 90 days")
        if disposition is Disposition.FAILED_VERIFICATION:
            return one("VERIFICATION_FAILED", OutcomeStatus.VERIFICATION_FAILED,
                       "Lock outreach for 24 hours")
        if record.ended_for_abuse:
            return one("ABUSIVE_CALL_ENDED", OutcomeStatus.ESCALATED,
                       "A person decides whether to call again",
                       [RecordedOutcome("ESCALATE_CARE_COORDINATOR",
                                        next_action="Review the call before any further call")])
        if disposition is Disposition.UNREACHABLE:
            if record.greeting_result == "identity_declined":
                return one("IDENTITY_DECLINED", OutcomeStatus.UNREACHABLE, "Retry later")
            if record.greeting_result == "voicemail":
                return one("MACHINE_DETECTED_NO_MESSAGE", OutcomeStatus.UNREACHABLE, "Retry queue")
            if record.greeting_result == "busy":
                return one("BUSY", OutcomeStatus.UNREACHABLE,
                           "Retry later: the patient could not talk")
            return one("THIRD_PARTY_NO_CONTACT", OutcomeStatus.UNREACHABLE, "Retry later")
        if disposition is Disposition.SERVICE_FAILURE:
            return one("SYSTEM_FAILURE", OutcomeStatus.ESCALATED, "Team member to call back",
                       [RecordedOutcome("ESCALATE_SYSTEM_FAILURE")])
        if disposition is Disposition.ESCALATED:
            reasons = {e.reason for e in record.escalations}
            for reason, code, action in ESCALATED_HEADLINE:
                if reason in reasons:
                    return one(code, OutcomeStatus.ESCALATED, action)
            return one("HUMAN_CALLBACK_SCHEDULED", OutcomeStatus.ESCALATED,
                       "A team member reviews the call and calls back")
        return one("CALL_DROPPED_PENDING", OutcomeStatus.UNREACHABLE, "Retry queue")

    def _summary(self, disposition: Disposition) -> str:
        record = self.record
        next_action = _next_action(disposition, record)
        text = build_call_summary(
            care_gap=self._care_gap, answered=True, identity_verified=record.identity_verified,
            disposition=disposition, barriers=record.barriers, escalations=record.escalations,
            appointment=record.appointment, next_action=next_action, callback=record.callback,
        )
        if record.answers:
            text += " Answers: " + "; ".join(
                f"{key.replace('_', ' ')}: {value}" for key, value in record.answers.items()) + "."
        if record.safety_interventions:
            text += " Safety system stepped in: " + ", ".join(
                item.replace("_", " ") for item in record.safety_interventions) + "."
        return text

    def _callback(self, next_action: str) -> CallbackPlan | None:
        callback = self.record.callback
        if callback is None:
            return None
        if callback.outside_callback_hours:
            # The patient kept a time the agent does not call at: a person arranges it.
            return CallbackPlan(
                f"Patient asked for '{callback.preferred_time}' "
                f"({callback.callback_at:%a %d %b %H:%M}), outside calling hours: arrange by hand")
        return CallbackPlan(next_action, at=callback.callback_at)


_DENIAL = re.compile(
    r"^\W*(no|nope|nah|not me|wrong (number|person)|you have the wrong|there'?s no(one| one)|"
    r"no one by that name|(he|she|they)('s| is| are) not (here|home|available))\b",
    re.IGNORECASE,
)


def _not_the_patient(record: CallRecord) -> bool:
    """The person who answered said, at the greeting, that they are not the patient."""
    if record.identity_verified:
        return False
    first = next((e.text for e in record.transcript if e.speaker == Speaker.PATIENT), "")
    return bool(_DENIAL.search(first))


def _next_action(disposition: Disposition, record: CallRecord) -> NextAction:
    if record.do_not_contact:
        return NextAction.DO_NOT_CONTACT
    if record.escalations:
        return NextAction.HUMAN_REVIEW
    if record.contact_invalid:
        return NextAction.UPDATE_CONTACT_DETAILS
    return {
        Disposition.COMPLETED: NextAction.VERIFY_COMPLETION_RECORD,
        Disposition.APPOINTMENT_SCHEDULED: NextAction.SEND_APPOINTMENT_REMINDER,
        Disposition.CALLBACK_REQUESTED: NextAction.NAVIGATOR_CALLBACK,
        Disposition.REFUSED: NextAction.CLOSE_OUTREACH,
        Disposition.FAILED_VERIFICATION: NextAction.HUMAN_REVIEW,
        Disposition.ESCALATED: NextAction.HUMAN_REVIEW,
    }.get(disposition, NextAction.RETRY_CALL)
