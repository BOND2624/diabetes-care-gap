"""
Tools the realtime model can call during a call.

The model ASKS, the code DECIDES:
  * verify_identity compares the date of birth in code; the model never sees the real one.
  * Every tool except a few safe ones is locked until identity is verified.
  * Only slots the code offered can be booked; booking is atomic.
  * Callback times are resolved and clamped to quiet hours in code.
Each tool returns a small JSON result. Two fields guide the model:
  "say"  - exact words to speak (used where wording matters, e.g. a failed verification)
  "next" - what to do next in the call flow
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import date as date_type
from datetime import datetime
from enum import StrEnum

from app.conversation.adapters.contracts import Choice
from app.voice_agent.call_record import CallRecord
from app.voice_agent.call_timing import resolve_callback
from app.voice_agent.clinic import ClinicConfig
from app.voice_agent.domain import (
    CARE_GAP_PLAIN_LANGUAGE,
    AppointmentSlot,
    Barrier,
    CallbackRequest,
    CallingHours,
    CareGap,
    Disposition,
    EscalationReason,
    Patient,
    QuestionKey,
    Speaker,
    TimeOfDay,
    availability_words,
    spoken_moment,
    spread_out,
)
from app.voice_agent.evidence import Evidence, claims_done, yes_or_no
from app.voice_agent.extractors import possible_dates
from app.voice_agent.guardrails import redact_sensitive, stated_barriers
from app.voice_agent.record_audit import PATIENT_DRIVEN_ESCALATIONS
from app.voice_agent.safety_messages import SafetyMessages
from app.voice_agent.scheduling import AppointmentScheduler, SlotUnavailableError
from app.voice_agent.zones import as_zone

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]

_DATES_OFFERED = 2      # the chat offers the next two dates that have free slots
_ALL_SLOTS = 1000       # every free slot in the campaign's days (grouped by date in code)


_ORDINAL_WORDS = (
    "", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
    "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
    "eighteenth", "nineteenth", "twentieth", "twenty-first", "twenty-second", "twenty-third",
    "twenty-fourth", "twenty-fifth", "twenty-sixth", "twenty-seventh", "twenty-eighth",
    "twenty-ninth", "thirtieth", "thirty-first",
)


def mentions_day(text: str, moment: datetime) -> bool:
    """Whether a line already names this day, however a person says it: 'November 24', or
    'Tuesday the twenty-fourth' / 'Tuesday the 24th' (so the code doesn't add a second read-back)."""
    lowered = text.lower().replace("\u2011", "-")
    if f"{moment:%B} {moment.day}".lower() in lowered:
        return True
    if f"{moment:%A}".lower() not in lowered:
        return False
    word = _ORDINAL_WORDS[moment.day]
    return bool(re.search(rf"\b({moment.day}(st|nd|rd|th)?|{word}|{word.replace('-', ' ')})\b", lowered))


def _ordinal_day(day: int) -> str:
    if 11 <= day <= 13:
        return f"{day}th"
    return f"{day}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th') }"


def _day_words(day: date_type) -> str:
    """'21 November'."""
    return f"{day.day} {day:%B}"


def _clock(moment: datetime) -> str:
    """'2:00 PM'."""
    return f"{moment.hour % 12 or 12}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def _slots(count: int) -> str:
    return f"{count} {'slot' if count == 1 else 'slots'}"


class CallControl(StrEnum):
    """What a tool asks the phone line to do once the agent has finished speaking."""
    HANG_UP = "hang_up"
    TRANSFER_TO_HUMAN = "transfer_to_human"


_AGENT_ESCALATION_REASONS = [
    EscalationReason.SAFETY_CONCERN, EscalationReason.MENTAL_HEALTH_CRISIS, EscalationReason.CLINICAL_QUESTION,
    EscalationReason.HUMAN_REQUESTED, EscalationReason.UNRESOLVED_CONVERSATION,
    EscalationReason.BARRIER_SUPPORT,
]


def _tool(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": required or []},
    }


TOOL_DEFINITIONS: list[dict] = [
    _tool("verify_identity", "Check the caller's date of birth against our records.",
          {"date_of_birth": {"type": "string", "description": "Date of birth exactly as the caller said it."}},
          ["date_of_birth"]),
    _tool("report_unable_to_reach", "The person who answered is not the patient, or will not confirm who they are.",
          {"reason": {"type": "string", "enum": ["wrong_number", "not_available"]},
           "patient_words": {"type": "string", "description":
                             "Copy what the caller said (e.g. 'wrong number'). Checked against what they said."}},
          ["reason", "patient_words"]),
    _tool("save_answer", "Store the patient's answer to a question you ASKED and they ANSWERED. Never guess.",
          {"question_key": {"type": "string", "enum": [q.value for q in QuestionKey]},
           "patient_words": {"type": "string", "description":
                             "Copy the patient's own words that answer it. Checked against what they said."}},
          ["question_key", "patient_words"]),
    _tool("record_care_already_completed", "ONLY if the patient clearly said the care item WAS already done.",
          {"patient_words": {"type": "string", "description":
                             "Copy the patient's own words saying it was done. Checked against what they said."},
           "details": {"type": "string", "description": "Where/when, if they said."}},
          ["patient_words"]),
    _tool("record_barriers", "Record barriers the patient actually stated. Never infer.",
          {"barriers": {"type": "array", "items": {"type": "string", "enum": [b.value for b in Barrier]}},
           "patient_words": {"type": "string", "description":
                             "Copy the patient's own words. Checked against what they said."}},
          ["barriers", "patient_words"]),
    _tool("find_appointment_slots", "Look up the open appointments for this patient's care item. Call it as "
                                    "soon as they agree to book, with NO date: it returns the next two dates "
                                    "that have free slots and how many each has. When they choose a date, call "
                                    "it again WITH that date to get that day's free times. Never ask about "
                                    "mornings or afternoons.",
          {"date": {"type": "string", "description": "YYYY-MM-DD: one of the dates it returned, once the "
                                                     "patient chose it. Leave empty for the next dates."}}),
    _tool("book_appointment", "Book the slot the patient chose (from find_appointment_slots) ONLY after they "
                              "confirmed the date and time you repeated to them. Booking a different slot later "
                              "in the call CHANGES the booking; the old slot is released.",
          {"slot_id": {"type": "string"}}, ["slot_id"]),
    _tool("request_callback", "Patient wants to be called back later.",
          {"preferred_time": {"type": "string", "description": "The patient's own words asking for the callback, "
                                                              "e.g. 'tomorrow at 5 pm'. Checked against what they said."},
           "preferred_datetime_iso": {"type": "string", "description":
                                      "Your best guess of that time as YYYY-MM-DDTHH:MM, using the current date "
                                      "and time in your instructions. Leave empty if they gave no usable time."},
           "reason": {"type": "string"},
           "keep_requested_time": {"type": "boolean", "description":
                                   "Only after the tool said the time is outside callback hours AND the patient "
                                   "still wants that time: hand it to the care team to arrange."}},
          ["preferred_time"]),
    _tool("record_refusal", "Patient declines follow-up. do_not_contact=true if they asked not to be called again.",
          {"do_not_contact": {"type": "boolean"},
           "patient_words": {"type": "string", "description":
                             "Copy the patient's words declining. Checked against what they said."}},
          ["do_not_contact", "patient_words"]),
    _tool("escalate_to_human", "Hand something to the human care team.",
          {"reason": {"type": "string", "enum": [r.value for r in _AGENT_ESCALATION_REASONS]},
           "details": {"type": "string", "description": "Short note for the care team."},
           "patient_words": {"type": "string", "description":
                             "Copy what the patient said that needs the care team (their question, their request "
                             "for a person, their symptom). Required except for unresolved_conversation. "
                             "Checked against what they said."},
           "transfer_now": {"type": "boolean", "description": "true ONLY if the patient asked to speak to a "
                                                               "person, or for a safety concern or crisis. Ignored "
                                                               "otherwise."}},
          ["reason", "details", "transfer_now", "patient_words"]),
    _tool("end_call", "End the call. Say goodbye BEFORE calling this."),
]

# A yes/no answer only counts for the question the agent actually asked just before it.
_QUESTION_TOPICS = {
    QuestionKey.AWARE_CARE_DUE: re.compile(r"\b(due|know|knew|aware|heard|realiz|realis|expect)"),
    QuestionKey.NEEDS_REMINDER: re.compile(r"\bremind"),
    QuestionKey.REASON_NOT_DONE: re.compile(r"\b(hard|difficult|stop|reason|why|kept you|prevent|get it done|"
                                            r"got round|got around|able to)"),
}
# Plain reasons that are not barriers (a barrier is recognised by stated_barriers and recorded as one).
_REASON_WORDS = [("forgot", re.compile(r"\b(forg[eo]t|remember|slipped my mind)")),
                 ("busy", re.compile(r"\b(busy|no time|work|kids|haven't got (round|around))")),
                 ("nothing", re.compile(r"\b(nothing|no reason|not really|no,? nothing)\b"))]
# Only these reasons may transfer the call to a person right away.
_TRANSFER_REASONS = {EscalationReason.HUMAN_REQUESTED, EscalationReason.SAFETY_CONCERN,
                     EscalationReason.MENTAL_HEALTH_CRISIS}
_GOODBYE = re.compile(r"\b(goodbye|good bye|bye|take care|have a (great|good|nice|lovely) (day|evening|one))\b",
                      re.IGNORECASE)
_ANY_TIME = re.compile(r"\b(any ?time|whenever|doesn't matter|does not matter|no preference|any of (them|those))\b")

# Tools that are safe to use before identity is verified (they reveal no health information).
# request_callback too: a patient who doesn't want to talk now is offered a callback without
# being asked for the date of birth (its answer says nothing about the care item).
_ALLOWED_BEFORE_VERIFICATION = {"verify_identity", "report_unable_to_reach", "record_refusal",
                                "escalate_to_human", "end_call", "request_callback"}


class CallToolkit:
    def __init__(
        self,
        patient: Patient,
        care_gap: CareGap,
        record: CallRecord,
        scheduler: AppointmentScheduler,
        care_team_phone: str,
        *,
        call_id: str = "",
        clock: Clock,
        callback_hours: CallingHours,         # when a callback may happen; its timezone is the call's clock
        clinic: ClinicConfig,                 # what "morning"/"evening" mean, the default callback time
        messages: SafetyMessages,             # fixed lines the code says (confirmations, goodbye)
        shows_buttons: bool = True,           # chat: dates and times are buttons; a voice call has none
    ) -> None:
        self._messages = messages
        self._shows_buttons = shows_buttons
        self._callback_hours = callback_hours
        self._zone_name = callback_hours.timezone
        self._clinic = clinic
        self._evidence = Evidence(lambda: record.transcript)    # what the patient actually said
        self._unconfirmed_callback: CallbackRequest | None = None
        self._offered_callbacks: list[datetime] = []        # callback times the agent offered (outside hours)
        self._transfer_line: str | None = None
        self._booking_confirmed = False                     # the patient has heard the booked time
        self._callback_confirmed = False                    # the patient has heard the callback time
        self._patient = patient
        self._care_gap = care_gap
        self._record = record
        self._scheduler = scheduler
        self._care_team_phone = care_team_phone
        self._call_id = call_id
        self._clock = clock
        self._zone = as_zone(callback_hours.timezone)
        self._dob_attempts = 0
        self._offered_slots: dict[str, AppointmentSlot] = {}
        self._offered_times: list[AppointmentSlot] = []      # the free times of the date the patient chose
        self._times_offered_at = 0                          # transcript length when those times were offered
        self.choices: list[Choice] = []                      # buttons for the chat (dates, then times)
        self.pending_control: CallControl | None = None
        self._pending_readback: AppointmentSlot | None = None
        self._handlers: dict[str, Callable[..., dict]] = {
            "verify_identity": self.verify_identity,
            "report_unable_to_reach": self.report_unable_to_reach,
            "save_answer": self.save_answer,
            "record_care_already_completed": self.record_care_already_completed,
            "record_barriers": self.record_barriers,
            "find_appointment_slots": self.find_appointment_slots,
            "book_appointment": self.book_appointment,
            "request_callback": self.request_callback,
            "record_refusal": self.record_refusal,
            "escalate_to_human": self.escalate_to_human,
            "end_call": self.end_call,
        }

    # ------------------------------------------------------------------ dispatcher
    def execute(self, name: str, arguments_json: str) -> dict:
        """Run one tool call from the model. Never raises: errors go back to the model as data."""
        handler = self._handlers.get(name)
        if handler is None:
            return {"error": f"Unknown tool '{name}'."}
        try:
            arguments = json.loads(arguments_json or "{}")
        except json.JSONDecodeError:
            return {"error": "Arguments were not valid JSON."}
        if name not in _ALLOWED_BEFORE_VERIFICATION and not self._record.identity_verified:
            return {"error": "identity_not_verified",
                    "next": "Verify the caller's date of birth with verify_identity first."}

        self._record.tools_called.append(name)
        try:
            result = handler(**arguments)
        except TypeError:
            result = {"error": f"Invalid arguments for '{name}'."}
        logger.debug("tool %s -> %s", name, result)   # arguments are not logged: they can contain a date of birth
        return result

    def apply_confirmations(self, reply: str, *, ending: bool = False) -> str:
        """Guarantees, whatever the model wrote (text mode; audio uses closing_line):
        the patient hears the exact booked appointment and callback time at least once, and a goodbye at the end."""
        additions = []
        slot, self._pending_readback = self._pending_readback, None
        if slot and not mentions_day(reply, slot.local_start(self._zone_name)):
            additions.append(f"You're booked for {slot.spoken(self._zone_name)}.")
        if slot:
            self._booking_confirmed = True
        callback, self._unconfirmed_callback = self._unconfirmed_callback, None
        if callback and not callback.outside_callback_hours and not mentions_day(reply, callback.callback_at):
            additions.append(f"We'll call you back on {_spoken(callback.callback_at)}.")
        if callback:
            self._callback_confirmed = True
        text = " ".join([reply.strip(), *additions]).strip()
        if ending and text and not _GOODBYE.search(text):
            text += " " + self._messages.goodbye()
        return text

    def note_agent_said(self, text: str) -> None:
        """The agent's finished line (any mode): anything it confirmed no longer needs adding by the code."""
        slot = self._pending_readback
        if slot and mentions_day(text, slot.local_start(self._zone_name)):
            self._pending_readback, self._booking_confirmed = None, True
        callback = self._unconfirmed_callback
        if callback and mentions_day(text, callback.callback_at):
            self._unconfirmed_callback, self._callback_confirmed = None, True
        if self._transfer_line and "connect" in text.lower():
            self._transfer_line = None

    def needs_closing_line(self, last_agent_line: str) -> bool:
        """Ending now would leave the patient without the outcome or a goodbye."""
        unconfirmed = self._pending_readback or self._unconfirmed_callback or self._transfer_line
        return bool(unconfirmed) or not _GOODBYE.search(last_agent_line or "")

    def closing_line(self) -> str:
        """What the code says when the model hangs up without a word: the outcome of the call, then goodbye.
        Built from the RECORD, so it can never contradict what was saved."""
        record = self._record
        if self._transfer_line:
            return self._transfer_line
        if record.disposition == Disposition.FAILED_VERIFICATION and not record.contact_invalid:
            return self._verification_failed_result()["say"]
        parts = []                    # only what the patient has NOT heard yet (never repeat a confirmation)
        if record.appointment:
            if not self._booking_confirmed:
                parts.append(f"You're booked for {record.appointment.spoken(self._zone_name)}.")
        elif record.callback and record.callback.outside_callback_hours:
            parts.append(self._messages.callback_arranged_by_team())
        elif record.callback:
            if not self._callback_confirmed:
                parts.append(f"We'll call you back on {_spoken(record.callback.callback_at)}.")
        elif record.do_not_contact:
            parts.append(self._messages.will_not_call_again())
        elif record.disposition == Disposition.REFUSED:
            parts.append(self._messages.no_follow_up())
        elif record.disposition == Disposition.COMPLETED:
            parts.append(self._messages.records_will_be_updated())
        elif record.has_escalation(EscalationReason.BARRIER_SUPPORT):
            parts.append(self._messages.navigator_will_help())
        elif record.escalations:
            parts.append(self._messages.care_team_will_follow_up())
        self._pending_readback, self._unconfirmed_callback = None, None
        return " ".join([*parts, self._messages.thanks_goodbye()])

    # ------------------------------------------------------------------ identity
    def verify_identity(self, date_of_birth: str) -> dict:
        if self._record.identity_verified:
            return self._verified_result()
        if self._dob_attempts >= self._clinic.max_dob_attempts:
            return self._verification_failed_result()

        readings = possible_dates(date_of_birth)
        if not readings:   # no full date heard: doesn't count as a failed attempt
            return {"verified": False,
                    "say": "Sorry, I didn't catch that. Could you tell me your full date of birth, including the year?"}
        if self._patient.date_of_birth in readings:
            self._record.identity_verified = True
            return self._verified_result()

        self._dob_attempts += 1
        if self._dob_attempts >= self._clinic.max_dob_attempts:
            self._record.disposition = Disposition.FAILED_VERIFICATION
            return self._verification_failed_result()
        return {"verified": False, "attempts_remaining": self._clinic.max_dob_attempts - self._dob_attempts,
                "say": "Sorry, that doesn't match our records. Could you tell me your date of birth once more?"}

    def _verified_result(self) -> dict:
        return {"verified": True, "care_item": CARE_GAP_PLAIN_LANGUAGE[self._care_gap],
                "about_care_item": self._clinic.care_item_info.get(self._care_gap, ""),
                "next": "If they already asked to be called back at another time, call request_callback now. "
                        "Otherwise: thank them by first name, explain the purpose using care_item, say you can help "
                        "arrange it but cannot give medical advice, and ask if they knew it was due."}

    def _verification_failed_result(self) -> dict:
        return {"verified": False, "attempts_remaining": 0,
                "say": f"I'm sorry, I wasn't able to verify your identity, so I can't continue this call. "
                       f"You can reach our care team at {self._care_team_phone}. Goodbye.",
                "next": "Then call end_call."}

    def report_unable_to_reach(self, reason: str, patient_words: str = "") -> dict:
        if not self._evidence.find(patient_words):
            return {"error": "not_said_by_patient", "recorded": False,
                    "next": "Only record this if the caller said it (e.g. 'wrong number'). Copy their words."}
        if reason == "wrong_number":
            self._record.contact_invalid = True
            self._record.disposition = Disposition.FAILED_VERIFICATION
        else:
            self._record.disposition = Disposition.UNREACHABLE
        return {"recorded": True, "next": "Apologise briefly for the trouble, say goodbye, then call end_call."}

    # ------------------------------------------------------------------ questionnaire
    def save_answer(self, question_key: str, patient_words: str = "", answer: str = "") -> dict:
        if question_key not in {q.value for q in QuestionKey}:
            return {"error": f"Unknown question_key '{question_key}'."}
        quote = patient_words or answer
        if not self._evidence.find(quote):
            # The model paraphrased ("no I didn't know" for "no"). If the patient's LATEST line answers this very
            # question, the code saves THAT line: their real words, never the model's version.
            latest = self._evidence.latest_patient_line()
            if latest and self._answers_question(QuestionKey(question_key), latest):
                quote = latest
            else:
                return {"error": "not_said_by_patient", "saved": False,
                        "next": "The patient has not answered this yet. Don't mention it to them: ask the question "
                                "naturally when it fits, then save their answer."}
        key = QuestionKey(question_key)
        topic = _QUESTION_TOPICS.get(key)
        if topic:
            asked = self._evidence.question_before(quote)
            if not topic.search(asked.lower()):
                return {"error": "answer_to_a_different_question", "saved": False,
                        "next": f"Those words answered a different question (\"{asked}\"). Ask the patient this "
                                f"question first, then save their answer."}
        value = self._normalized_answer(key, quote)
        self._record.answers[question_key] = value
        self._record.answer_words[question_key] = redact_sensitive(quote)
        return {"saved": True, "recorded_as": value}

    def _answers_question(self, key: QuestionKey, line: str) -> bool:
        """Is `line` the patient's answer to a question about `key`?"""
        if key == QuestionKey.PREFERRED_TIME_OF_DAY:
            return bool(self._clinic.day_part_in(line) or _ANY_TIME.search(line.lower()))
        topic = _QUESTION_TOPICS.get(key)
        return bool(topic and topic.search(self._evidence.question_before(line).lower()))

    def _normalized_answer(self, key: QuestionKey, words: str) -> str:
        """A fixed value the summary can count: yes / no / unclear, or a part of the day."""
        if key == QuestionKey.PREFERRED_TIME_OF_DAY:
            return self._clinic.day_part_in(words) or ("any" if _ANY_TIME.search(words.lower()) else "unclear")
        if key == QuestionKey.REASON_NOT_DONE:
            barriers = stated_barriers(words)
            if barriers:
                return ", ".join(barriers)
            return next((name for name, pattern in _REASON_WORDS if pattern.search(words.lower())), "other")
        return yes_or_no(words)

    def record_care_already_completed(self, patient_words: str = "", details: str = "") -> dict:
        if self._record.appointment:
            return {"error": "already_booked", "recorded": False,
                    "next": "An appointment was booked in this call, so it cannot also be 'already done'. Ask the "
                            "patient to clarify; if they need it, keep the booking."}
        said = self._evidence.find(patient_words)
        if not said or not claims_done(patient_words) or not claims_done(said):
            return {"error": "not_said_by_patient", "recorded": False,
                    "next": "Don't mention this to the patient. They did NOT say it was already done"
                            + (f" (they said: \"{said}\")" if said else "") + ". Do not record it. Continue the call: "
                            "ask if anything makes it hard to get done, then offer to book it."}
        self._record.disposition = Disposition.COMPLETED
        return {"recorded": True, "next": "Thank them, say the care team will update their records, say goodbye, "
                                          "then call end_call."}

    def record_barriers(self, barriers: list[str], patient_words: str = "") -> dict:
        if not self._evidence.find(patient_words):
            return {"error": "not_said_by_patient", "recorded": [],
                    "next": "Don't mention this to the patient. Only record barriers they said, in their own "
                            "words."}
        known = {barrier.value for barrier in Barrier}
        valid = [Barrier(b) for b in barriers if b in known]
        self._record.add_barriers(valid, patient_words)
        return {"recorded": [b.value for b in valid],
                "next": "Acknowledge it kindly, then ask whether booking a time that suits them would let them "
                        "get it done. If yes, find slots and book. Only if a booking wouldn't help, note it and "
                        "escalate_to_human(reason='barrier_support') so someone from the team contacts them."}

    # ------------------------------------------------------------------ scheduling
    def find_appointment_slots(self, date: str = "", time_of_day: str = "any") -> dict:
        """Concrete availability, never "mornings or afternoons?".

        Without a date: the next two dates that have free slots, each with how many are free. With one of
        those dates: every free time that day. The chat shows each step as buttons (`choices`); the patient
        then confirms the date and time before book_appointment is called, and booking checks the slot again.
        `time_of_day` is accepted for older callers and ignored.
        """
        now = self._clock()
        slots = self._scheduler.find_slots(self._care_gap, now=now, time_of_day=TimeOfDay.ANY,
                                           limit=_ALL_SLOTS, zone=self._zone_name)
        by_day: dict[date_type, list[AppointmentSlot]] = {}
        for slot in slots:
            by_day.setdefault(slot.local_start(self._zone_name).date(), []).append(slot)
        if not by_day:
            self.choices = []
            return self._no_slots()
        next_days = list(by_day)[:_DATES_OFFERED]
        # How full each day is in words ("plenty of times", "a few times"), never a count of slots.
        listed = [{"date": day.isoformat(), "spoken": f"{day:%A} the {_ordinal_day(day.day)}",
                   "availability": availability_words(len(by_day[day]))} for day in next_days]
        if not date:
            self.choices = [Choice(f"{day.day} {day:%b}: {_slots(len(by_day[day]))}", _day_words(day), "date")
                            for day in next_days]
            if self._shows_buttons:
                say_it = ("The dates are shown to them as buttons. In ONE short sentence say you have a couple "
                          "of days coming up and ask which suits them; don't list counts or times.")
            else:
                say_it = ("Say the two days with how busy each is, in words, e.g. 'I've got Tuesday the "
                          "twenty-fourth, which has plenty of times, or Wednesday the twenty-fifth, which has a "
                          "few.' Never say a number of slots.")
            return {"available": True, "dates": listed,
                    "next": say_it + " Do NOT ask about mornings or afternoons. When they choose a date, call "
                                     "find_appointment_slots again with that date."}
        try:
            wanted = date_type.fromisoformat(date.strip())
        except ValueError:
            wanted = None
        if wanted is None or wanted not in by_day:
            return {"error": "no_free_slots_that_date", "dates": listed,
                    "next": "That date has no free time. Offer the dates listed here instead."}
        day_slots = by_day[wanted]
        self._offered_slots.update({slot.slot_id: slot for slot in day_slots})
        self._offered_times = day_slots
        self._times_offered_at = len(self._record.transcript)  # the patient's pick comes after this
        self.choices = [Choice(_clock(slot.local_start(self._zone_name)), _clock(slot.local_start(self._zone_name)),
                               "time") for slot in day_slots]
        options = [{"slot_id": slot.slot_id, "time": _clock(slot.local_start(self._zone_name)),
                    "description": slot.spoken(self._zone_name)} for slot in day_slots]
        confirm = ("When they choose, repeat the date and time and ask them to confirm. Only after a clear yes, "
                   "call book_appointment with its slot_id.")
        if self._shows_buttons:
            say_it = ("The times are shown to them as buttons: do NOT read them out. In one short sentence say "
                      "you've got these times that day and ask which they'd like. ")
        else:
            suggested = spread_out(options)
            say_it = ("Offer ONLY the suggested times, in natural words (e.g. 'nine in the morning, eleven, or "
                      "two in the afternoon'), and say other times that day are free too if none suit. If they "
                      "name another time, look for it in options. ")
            return {"available": True, "date": wanted.isoformat(), "spoken_date": _day_words(wanted),
                    "suggested": [option["time"] for option in suggested], "options": options,
                    "next": say_it + confirm}
        return {"available": True, "date": wanted.isoformat(), "spoken_date": _day_words(wanted),
                "options": options, "next": say_it + confirm}

    def picked_time(self, patient_text: str) -> bool:
        """The patient just chose one of the times offered (so the chat can show Confirm / Choose again)."""
        from app.conversation.nodes.picking import pick_time

        times = [slot.local_start(self._zone_name) for slot in self._offered_times]
        return bool(times) and pick_time(patient_text, times) is not None

    def take_choices(self) -> list[Choice]:
        """The buttons for the line the agent just said (shown once)."""
        choices, self.choices = self.choices, []
        return choices

    def _no_slots(self) -> dict:
        return {"available": False, "next": "Say there is no open appointment right now and a care navigator "
                                            "will call to find a time. Ask when suits them, then call "
                                            "request_callback."}

    def _patients_choice(self) -> AppointmentSlot | None:
        """The time the PATIENT chose among the offered times, from their own words (or the button they
        clicked) since the times were offered; the latest choice wins. None if they named none."""
        from app.conversation.nodes.picking import pick_time

        if not self._offered_times:
            return None
        times = [slot.local_start(self._zone_name) for slot in self._offered_times]
        said = [entry.text for entry in self._record.transcript[self._times_offered_at:]
                if entry.speaker == Speaker.PATIENT]
        for text in reversed(said):
            index = pick_time(text, times)
            if index is not None:
                return self._offered_times[index]
        return None

    def book_appointment(self, slot_id: str) -> dict:
        # What is booked follows the patient's own choice, not the id the model copied: with many
        # times on offer, the model can pass the wrong one (the patient chose 11:00, 9:30 was booked).
        chosen = self._patients_choice()
        corrected_from = None
        if chosen is not None and chosen.slot_id != slot_id:
            corrected_from, slot_id = slot_id, chosen.slot_id
        current = self._record.appointment
        if current and current.slot_id == slot_id:          # asked twice for the same slot: it IS booked
            return {"booked": True, "already_booked": True, "description": current.spoken(self._zone_name),
                    "next": "It is already booked: do not book it again. Read back this date, time and place."}
        if slot_id not in self._offered_slots:
            return {"error": "Only a slot_id returned by find_appointment_slots can be booked."}
        try:
            booked = self._scheduler.book(slot_id, self._patient.patient_token, self._call_id, self._clock())
        except SlotUnavailableError:
            self._offered_slots.pop(slot_id, None)
            return {"error": "That slot was just taken by someone else.",
                    "next": "Apologise and call find_appointment_slots again."}
        changed_from = None
        if current:                                         # the patient changed their mind: one booking only
            self._scheduler.release(current.slot_id, self._patient.patient_token, self._call_id)
            changed_from = current.spoken(self._zone_name)
        self._record.appointment = booked
        self._record.disposition = Disposition.APPOINTMENT_SCHEDULED
        self._record.callback, self._unconfirmed_callback = None, None   # booked now: no callback needed
        self._booking_confirmed = False
        self._pending_readback = booked
        if corrected_from is not None:
            self._record.safety_interventions.append("booking_matched_to_patients_choice")
        result = {"booked": True, "description": booked.spoken(self._zone_name),
                  "next": "Read back exactly this date, time and place, then ASK if they'd like a reminder the day "
                          "before. Only after they answer, save it with save_answer (needs_reminder, their words). "
                          "Then thank them, say goodbye and call end_call."}
        if changed_from:
            result["changed_from"] = changed_from
            result["next"] = f"Their booking was CHANGED from {changed_from}; that slot is released. " + result["next"]
        return result

    def request_callback(self, preferred_time: str = "", preferred_datetime_iso: str = "", reason: str = "",
                         keep_requested_time: bool = False) -> dict:
        """
        Inside callback hours -> booked. Outside -> NOT booked: the agent explains the hours and offers the
        nearest times we can call. If the patient still wants their own time (keep_requested_time=true), it is
        recorded and handed to the care team to arrange, instead of being moved silently.
        """
        if not self._backed_by_patient(preferred_time):
            return {"error": "not_said_by_patient", "scheduled": False,
                    "next": "Only schedule a callback the patient asked for. Ask when suits them, then call "
                            "request_callback with their own words."}
        if self._record.appointment:
            return {"error": "already_booked", "scheduled": False,
                    "next": f"An appointment is already booked in this call ({self._record.appointment.spoken(self._zone_name)})."
                            " Do not also schedule a callback. If they want to change the appointment, find new "
                            "slots and book the one they choose."}
        now = self._clock().astimezone(self._zone)
        result = resolve_callback(now, preferred_time, preferred_datetime_iso, hours=self._callback_hours,
                                  clinic=self._clinic)
        if result.allowed:
            self._save_callback(preferred_time, result.requested, result.resolved_by, reason)
            return {"scheduled": True, "callback_time": _spoken(result.requested),
                    "next": "Confirm this callback day and time to them, thank them, say goodbye, then call end_call."}
        we_can_call = self._callback_hours.spoken()
        self._offered_callbacks = list(result.alternatives)       # the patient may simply say "yes, that one"
        if not keep_requested_time:
            return {"scheduled": False, "outside_callback_hours": True,
                    "requested_time": _spoken(result.requested), "we_can_call": we_can_call,
                    "alternatives": [_spoken(moment) for moment in result.alternatives],
                    "next": f"Do NOT confirm their time. Kindly explain that the clinic can only call back "
                            f"{we_can_call}, and offer the alternatives. When they pick a time, call request_callback "
                            f"again with it. If they still want their own time, call request_callback again with "
                            f"the same words and keep_requested_time=true."}
        self._save_callback(preferred_time, result.requested, result.resolved_by, reason, outside_callback_hours=True)
        return {"scheduled": False, "handed_to_care_team": True, "requested_time": _spoken(result.requested),
                "next": "Tell them a member of the care team will contact them to arrange a call at that time. "
                        "Thank them, say goodbye, then call end_call."}

    def _backed_by_patient(self, words: str) -> bool:
        """The patient asked for this callback: their words are in the transcript, or they said yes to a time
        the agent offered (e.g. 'yes, the 7 PM one')."""
        if self._evidence.find(words):
            return True
        lines = self._evidence.patient_lines()
        if not (self._offered_callbacks and lines and yes_or_no(lines[-1]) == "yes"):
            return False
        now = self._clock().astimezone(self._zone)
        asked = resolve_callback(now, words, None, hours=self._callback_hours, clinic=self._clinic).requested
        return asked in self._offered_callbacks

    def _save_callback(self, words: str, moment: datetime, resolved_by: str, reason: str, *,
                       outside_callback_hours: bool = False) -> None:
        self._record.callback = CallbackRequest(redact_sensitive(words), moment, resolved_by, redact_sensitive(reason),
                                                outside_callback_hours)
        self._record.disposition = Disposition.CALLBACK_REQUESTED
        self._unconfirmed_callback = None if outside_callback_hours else self._record.callback
        self._callback_confirmed = False

    def record_refusal(self, do_not_contact: bool, patient_words: str = "") -> dict:
        # One exception to "facts need the patient's words": an opt-out is honoured even without them (speech may
        # not have been transcribed), because calling someone who said "stop" is the worse mistake. The safety
        # monitor then puts it in front of a person to confirm (opt_out_unconfirmed).
        if not do_not_contact and not self._evidence.find(patient_words):
            return {"error": "not_said_by_patient", "recorded": False,
                    "next": "Only record a refusal the patient said. Copy their own words in patient_words."}
        if self._record.appointment:
            return {"error": "already_booked", "recorded": False,
                    "next": f"They booked {self._record.appointment.spoken(self._zone_name)} in this call. Ask "
                            "whether they want to keep it before recording a refusal."}
        self._record.disposition = Disposition.REFUSED
        self._record.do_not_contact = bool(do_not_contact)
        return {"recorded": True, "next": "Acknowledge politely without trying to persuade them, say goodbye, "
                                          "then call end_call."}

    # ------------------------------------------------------------------ hand-over and ending
    def escalate_to_human(self, reason: str, details: str = "", transfer_now: bool = False,
                          patient_words: str = "") -> dict:
        if reason not in {r.value for r in _AGENT_ESCALATION_REASONS}:
            return {"error": f"Unknown escalation reason '{reason}'."}
        escalation_reason = EscalationReason(reason)
        said = self._evidence.find(patient_words)
        if escalation_reason in PATIENT_DRIVEN_ESCALATIONS and not said:
            # A ticket for the care team must come from something the PATIENT said (Maria's call got a nurse
            # ticket for a question she never asked).
            return {"error": "not_said_by_patient", "recorded": False,
                    "next": "Escalate only for something the patient actually said: copy their words in "
                            "patient_words. If they asked nothing like that, just continue the call."}
        if (self._record.disposition == Disposition.FAILED_VERIFICATION
                and escalation_reason == EscalationReason.UNRESOLVED_CONVERSATION):
            # A failed identity check already has its own follow-up (retry, then human review). Escalating it as
            # an "unresolved conversation" would hide that result and stop the retries.
            return {"recorded": False, "next": "Not needed: the failed identity check is already followed up. "
                                               "Say the verification goodbye, then call end_call."}
        note = details or reason
        if said:
            note = f'{note} (patient said: "{patient_words}")'
        self._record.add_escalation(escalation_reason, note, patient_words=patient_words if said else None)

        if escalation_reason == EscalationReason.CLINICAL_QUESTION:
            # A question for a nurse never ends the call: the nurse calls back, and the agent carries on.
            return {"recorded": True, "next": "Say a nurse from the care team will call them back about that question, "
                                              "then continue the call where you were (offer to book if not done)."}
        if escalation_reason == EscalationReason.BARRIER_SUPPORT:
            if self._record.appointment:          # they booked anyway: the barrier didn't stop them
                return {"recorded": True, "next": "They are booked; just close the call warmly."}
            self._record.disposition = Disposition.ESCALATED
            return {"recorded": True, "next": "Tell them a care navigator from the team will call them to help with "
                                              "this. Do not offer anything else. Thank them, say goodbye, then "
                                              "call end_call."}
        self._record.disposition = Disposition.ESCALATED
        if escalation_reason == EscalationReason.MENTAL_HEALTH_CRISIS:
            # Always the crisis line and a person, whatever transfer_now says.
            self.pending_control = CallControl.TRANSFER_TO_HUMAN
            self._transfer_line = self._messages.crisis()
            return {"recorded": True, "say": self._transfer_line}
        if transfer_now and escalation_reason in _TRANSFER_REASONS:
            self.pending_control = CallControl.TRANSFER_TO_HUMAN
            self._transfer_line = self._messages.connecting_to_team()
            return {"recorded": True, "say": self._transfer_line}
        return {"recorded": True, "next": "Follow the SAFETY RULES for this situation, then call end_call."}

    def end_call(self) -> dict:
        if self.pending_control is None:
            self.pending_control = CallControl.HANG_UP
        return {"ok": True}


def _spoken(moment: datetime) -> str:
    """'Wednesday, November 18th at 5 in the evening'."""
    return spoken_moment(moment)
