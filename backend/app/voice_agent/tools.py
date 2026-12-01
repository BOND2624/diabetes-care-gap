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

On a voice call (`exact_lines=True`) the CODE says each step's approved line itself (the model only chooses the
tool), ends the call where the flow ends, and answers a plain yes / no / "not now" at the fixed questions
(`flow_gate`). The realtime voice model paraphrases, pads ("let me check...") and forgets to act; this way every
call sounds the same and takes the same action, whatever the model does.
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
from app.voice_agent.call_conduct import (
    ABUSE_WARNING,
    IDENTITY_EXPLAIN,
    VISIT_CHANGE_VERIFY_FIRST,
    Conduct,
    abuse_goodbye,
    identity_declined_goodbye,
    legitimacy,
    visit_change_handed_over,
)
from app.voice_agent.call_conduct import classify as classify_conduct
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
    spoken_time,
    spread_out,
)
from app.voice_agent.evidence import Evidence, claims_done, pending_question, yes_or_no
from app.voice_agent.extractors import possible_dates
from app.voice_agent.greeting_gate import (
    BUSY_ASK_TIME,
    BUSY_GOODBYE,
    CALLBACK_BY_TEAM,
    IDENTITY_QUESTION,
    NOT_THE_PATIENT_GOODBYE,
    WRONG_NUMBER_GOODBYE,
    GreetingReply,
    asked_time,
    callback_goodbye,
)
from app.voice_agent.greeting_gate import classify as classify_greeting
from app.voice_agent.guardrails import SafetyGuard, redact_sensitive, stated_barriers
from app.voice_agent.record_audit import PATIENT_DRIVEN_ESCALATIONS
from app.voice_agent.safety_messages import SafetyMessages
from app.voice_agent.scheduling import (
    AlreadyBookedError,
    AppointmentScheduler,
    SlotUnavailableError,
)
from app.voice_agent.zones import as_zone

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]

_DATES_OFFERED = 2      # the chat offers the next two dates that have free slots
_ALL_SLOTS = 1000       # every free slot in the campaign's days (grouped by date in code)

# Voice calls: the call's questions and closing lines, said by the code exactly as approved (see the prompt's
# CALL FLOW; the wording is the same).
REASON_QUESTION = "Has anything made it hard to get it done so far?"
BOOK_QUESTION = "Would you like me to book it for you now?"
BARRIER_QUESTION = ("I'm sorry, that's tough. If I booked a time that suits you, do you think you'd be able to "
                    "make it?")
CALLBACK_QUESTION = "No problem, we can call back at a better time. When would suit you?"
ALREADY_DONE_GOODBYE = "Thanks for letting me know. Our care team will update your records. Take care, goodbye."
OPT_OUT_GOODBYE = "Of course, I understand. We won't call you about this again. Goodbye."
NOT_REACHED_GOODBYE = "Okay, no problem. We'll try again another time. Thanks, goodbye."
STUCK_GOODBYE = ("I'm sorry, I'm having trouble understanding. Someone from our care team will call you back. "
                 "Goodbye.")
ENGLISH_ONLY_GOODBYE = ("I'm sorry, I can only speak English on this call. Someone from our care team will call you "
                        "back to help. Goodbye.")
_ACKS = ("Okay.", "Got it.", "I see.")    # one before a question, never the same one twice in a row
_BARRIER_WORDS = {
    Barrier.TRANSPORTATION: "getting there", Barrier.COST: "the cost", Barrier.SCHEDULING: "fitting it around work",
    Barrier.MEDICATION_ACCESS: "getting your prescriptions", Barrier.HEALTH_LITERACY: "understanding the instructions",
    Barrier.LANGUAGE: "the language",
}
# At "Would you like me to book it?": the patient can't do it now and wants another time (not a refusal).
_NOT_NOW = re.compile(r"\b(busy|not (right )?now|later|another (time|day)|call (me )?back|bad time|at work|driving|"
                      r"in a meeting|no time (right )?now)\b")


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


def _day_name(day: date_type) -> str:
    """'Friday the 27th': how every slot line names a day."""
    return f"{day:%A} the {_ordinal_day(day.day)}"


def _and_days(days: list[date_type]) -> str:
    names = [_day_name(day) for day in days]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _or_days(days: list[date_type]) -> str:
    names = [_day_name(day) for day in days]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" or {names[-1]}"


def _parse_day(text: str) -> date_type | None:
    try:
        return date_type.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None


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
                                    "soon as they agree to book, with NO date: it returns the next two open "
                                    "days. When they choose a day, call it again WITH that date to get that "
                                    "day's free times. Say its 'say' line exactly. Never ask about mornings "
                                    "or afternoons.",
          {"date": {"type": "string", "description": "YYYY-MM-DD: the day the patient chose. Leave empty for "
                                                     "the next open days."},
           "dates": {"type": "array", "items": {"type": "string"},
                     "description": "YYYY-MM-DD: EVERY day the patient asked about when they name more than one "
                                    "(e.g. 'the 28th or 29th')."}}),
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
# Words that also give the REASON it wasn't done ("yes I did, but couldn't complete it").
_GIVES_A_REASON = re.compile(r"\b(but|because|due to|couldn'?t|could not|can'?t|didn'?t have|no time|too busy|busy|"
                             r"forgot|haven'?t had|never got)\b")
# The agent asking a question the patient may already have answered (strict: the whole idea).
_ASKS_AGAIN = {
    QuestionKey.AWARE_CARE_DUE: re.compile(r"\b(did you know|were you aware|knew it|know it was due)\b"),
    QuestionKey.REASON_NOT_DONE: re.compile(r"\b(made it hard|anything (made|stopped|kept|got in)|what'?s (stopped|kept|"
                                            r"made)|why (it|you) (hasn'?t|haven'?t|didn'?t))\b"),
    QuestionKey.NEEDS_REMINDER: re.compile(r"\breminder\b"),
}
# The patient asking for the question again: then it may be repeated.
_CLARIFYING = re.compile(r"\b(what|sorry|pardon|repeat|again|huh|didn'?t (hear|understand|catch)|come again)\b")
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

_SCHEDULING_TOOLS = {"find_appointment_slots", "book_appointment"}
_GUARD = SafetyGuard()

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
        organization_name: str = "clinic",    # who is calling (the "is this a scam?" answer)
        exact_lines: bool = False,            # voice call: the code says each step's line and ends the call itself
    ) -> None:
        self._exact = exact_lines
        self._steps_said: set[str] = set()                  # voice call: the fixed questions already asked
        self._last_step: str | None = None                  # the fixed question the patient is answering now
        self._last_step_line = ""
        self._acks = 0
        self._messages = messages
        self._organization_name = organization_name
        self._abuse_warnings = 0
        self._identity_refusals = 0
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
        self._asked_for_time = False                        # greeting: a busy caller was asked when suits them
        self._offered_slots: dict[str, AppointmentSlot] = {}
        self._offered_times: list[AppointmentSlot] = []      # the free times of the date the patient chose
        self._times_offered_at = 0                          # transcript length when those times were offered
        self._offered_days: list[date_type] = []            # the open days the patient was offered
        self._days_offered_at = 0                           # transcript length when those days were offered
        self.choices: list[Choice] = []                      # buttons for the chat (dates, then times)
        self.pending_control: CallControl | None = None
        # A fixed line the CODE must say instead of the model's reply this turn: (line, end_call).
        self.forced_line: tuple[str, bool] | None = None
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
        if name != "end_call":
            self._last_step = None        # the model acted on the patient's answer itself: flow_gate stays out
        try:
            result = handler(**arguments)
        except TypeError:
            result = {"error": f"Invalid arguments for '{name}'."}
        except Exception:
            if name not in _SCHEDULING_TOOLS:
                raise
            # The booking system failed (database down, timeout): never a crashed call. A person books it.
            logger.exception("Scheduling tool %s failed", name)
            self._record.disposition = Disposition.SERVICE_FAILURE
            self.choices = []
            result = {"error": "scheduling_unavailable",
                      "say": "I'm sorry, our booking system isn't responding right now. Someone from our care team "
                             "will call you to get it booked.",
                      "next": "Then thank them, say goodbye and call end_call. Do not offer times."}
            self._ending(result)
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
        if self._last_step and self._last_step_line not in text:
            self._last_step = None             # something else was said since: the patient answers that now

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

    # ------------------------------------------------------------------ greeting gate
    def greeting_gate(self, text: str) -> tuple[str, bool] | None:
        """Before identity is verified, CODE (not the model) answers a caller who is busy, is not the patient,
        says it's a wrong number, or is a voicemail, with a fixed line (app/voice_agent/greeting_gate.py).
        Returns (line, end_call); an empty line means hang up saying nothing. None: the call goes on."""
        record = self._record
        if record.identity_verified or record.disposition is not None:
            return None
        first_line = len(self._evidence.patient_lines()) <= 1
        reply = classify_greeting(text, first_line=first_line, asked_for_time=self._asked_for_time)
        if reply is None:
            return None
        if reply is GreetingReply.VOICEMAIL:
            record.greeting_result = "voicemail"
            record.disposition = Disposition.UNREACHABLE
            return "", True
        if reply is GreetingReply.WRONG_NUMBER:
            record.contact_invalid = True
            record.disposition = Disposition.FAILED_VERIFICATION
            return WRONG_NUMBER_GOODBYE, True
        now = self._clock().astimezone(self._zone)
        if reply in (GreetingReply.BUSY, GreetingReply.GO_AHEAD) and asked_time(text, now, self._clinic):
            # A named time wins over "ok": "ok, Monday at 2" books the callback.
            booked = self._greeting_callback(text)
            if booked is not None:
                return booked
        if reply is GreetingReply.GO_AHEAD:
            self._asked_for_time = False
            return IDENTITY_QUESTION, False
        if reply is GreetingReply.NOT_THE_PATIENT:
            record.disposition = Disposition.UNREACHABLE
            return NOT_THE_PATIENT_GOODBYE, True
        if not self._asked_for_time:                      # busy, no time: asked ONCE when suits them
            self._asked_for_time = True
            return BUSY_ASK_TIME, False
        record.greeting_result = "busy"
        record.disposition = Disposition.UNREACHABLE
        return BUSY_GOODBYE, True

    # ------------------------------------------------------------------ conduct gate
    def conduct_gate(self, text: str) -> tuple[str, bool] | None:
        """Code answers, with a fixed line (app/voice_agent/call_conduct.py), a caller who won't give a date of
        birth, asks whether the call is a scam, wants to cancel or move a visit, or is abusive.
        Returns (line, end_call), or None. A safety concern (an emergency, an opt-out...) is never handled here."""
        record = self._record
        if self.pending_control is not None or _GUARD.inspect(text) is not None:
            return None
        kind = classify_conduct(text, verified=record.identity_verified)
        phone = self._care_team_phone
        if kind is None:
            return None
        if kind in (Conduct.ABUSE, Conduct.THREAT):
            if kind is Conduct.ABUSE and self._abuse_warnings == 0:
                self._abuse_warnings = 1
                return ABUSE_WARNING, False
            record.ended_for_abuse = True
            record.disposition = record.disposition or Disposition.ESCALATED
            return abuse_goodbye(phone), True
        if kind is Conduct.DOUBTS_LEGITIMACY:
            line = legitimacy(self._organization_name, phone)
            question = pending_question(record.transcript)
            if not question and not record.identity_verified:
                question = f"Am I speaking with {self._patient.first_name}?"   # back to the greeting
            return " ".join(part for part in (line, question) if part), False
        if kind is Conduct.REFUSES_IDENTITY:
            # Only an answer to the date-of-birth question ("I'd rather not say" means nothing on its own).
            if record.disposition is not None or "birth" not in pending_question(record.transcript).lower():
                return None
            if self._identity_refusals == 0:
                self._identity_refusals = 1
                return IDENTITY_EXPLAIN, False
            record.greeting_result = "identity_declined"     # not a failed check: no 24-hour lock
            record.disposition = Disposition.UNREACHABLE
            return identity_declined_goodbye(phone), True
        cancel = kind is Conduct.CANCEL_VISIT
        if not record.identity_verified:
            return VISIT_CHANGE_VERIFY_FIRST, False           # never confirm a visit exists before identity
        if record.appointment:                              # booked in THIS call
            if not cancel:
                return None                                 # the model offers other days; booking again moves it
            self._scheduler.release(record.appointment.slot_id, self._patient.patient_token, self._call_id)
            record.appointment, record.disposition, self._pending_readback = None, None, None
            return ("Okay, I've cancelled that booking. Would you like a different time, or shall we leave it "
                    "for now?"), False
        record.add_escalation(EscalationReason.VISIT_CHANGE,
                              f"Patient asked to {'cancel' if cancel else 'move'} their visit", patient_words=text)
        record.disposition = Disposition.ESCALATED
        return visit_change_handed_over(cancel), True

    def _greeting_callback(self, text: str) -> tuple[str, bool] | None:
        """The caller named a time to be called back. A callback time holds no health information, so it is
        booked before identity is checked."""
        result = self.request_callback(preferred_time=text)
        if result.get("scheduled"):
            return callback_goodbye(result["callback_time"]), True
        if result.get("outside_callback_hours"):
            self.request_callback(preferred_time=text, keep_requested_time=True)
            return CALLBACK_BY_TEAM, True
        return None

    # ------------------------------------------------------------------ identity
    def verify_identity(self, date_of_birth: str) -> dict:
        if self._record.identity_verified:
            return self._verified_result()
        if self._dob_attempts >= self._clinic.max_dob_attempts:
            return self._ending(self._verification_failed_result())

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
            return self._ending(self._verification_failed_result())
        return {"verified": False, "attempts_remaining": self._clinic.max_dob_attempts - self._dob_attempts,
                "say": "Sorry, that doesn't match our records. Could you tell me your date of birth once more?"}

    def _verified_result(self) -> dict:
        booked = self._already_booked()
        if booked:   # nothing to book: the visit already exists (scenario 23, duplicate prevention)
            return {"verified": True, "care_item": CARE_GAP_PLAIN_LANGUAGE[self._care_gap], **booked}
        care_item = CARE_GAP_PLAIN_LANGUAGE[self._care_gap]
        result = {"verified": True, "care_item": care_item,
                  "about_care_item": self._clinic.care_item_info.get(self._care_gap, ""),
                  "next": "If they already asked to be called back at another time, call request_callback now. "
                          "Otherwise: thank them by first name, explain the purpose using care_item, say you can "
                          "help arrange it but cannot give medical advice, and ask if they knew it was due."}
        return self._speak(result, "purpose", (
            f"Thanks, {self._patient.first_name}. I'm calling from the {self._organization_name} diabetes care "
            f"program. Our records show you may be due for {care_item}. I can help you book it, though I can't give "
            f"medical advice. Did you know it was due?"))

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
        return self._speak({"recorded": True, "next": "Apologise briefly for the trouble, say goodbye, then call "
                                                      "end_call."}, "not_reached", NOT_REACHED_GOODBYE, end=True)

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
            asked = self._evidence.question_before(quote).lower()
            # "Yes I did, but couldn't complete it" answers BOTH "did you know" and "why not yet".
            covers_reason = (key == QuestionKey.REASON_NOT_DONE and _GIVES_A_REASON.search(quote.lower())
                             and _QUESTION_TOPICS[QuestionKey.AWARE_CARE_DUE].search(asked))
            if not topic.search(asked) and not covers_reason:
                # Never quote the question back: the model would ask it again.
                return {"error": "answer_to_a_different_question", "saved": False,
                        "next": "Not saved: those words answered a different question. Never ask again something "
                                "the patient already answered. Ask this question only if you haven't asked it yet."}
        value = self._normalized_answer(key, quote)
        self._record.answers[question_key] = value
        self._record.answer_words[question_key] = redact_sensitive(quote)
        result: dict = {"saved": True, "recorded_as": value}
        if (key == QuestionKey.AWARE_CARE_DUE and _GIVES_A_REASON.search(quote.lower())
                and QuestionKey.REASON_NOT_DONE.value not in self._record.answers):
            if self._exact:          # "yes, but I couldn't get time off": the reason is saved too, in code
                return {**self.save_answer(QuestionKey.REASON_NOT_DONE.value, quote), "recorded_as": value}
            result["next"] = ("Their answer also says why it wasn't done: save the same words with "
                              "save_answer(question_key='reason_not_done') and do NOT ask what made it hard. Go on "
                              "from there.")
            return result
        if self._exact:
            return self._after_answer(key, quote, result)
        return result

    def _after_answer(self, key: QuestionKey, quote: str, result: dict) -> dict:
        """Voice call: the step after this answer, decided and said by the code."""
        if key == QuestionKey.AWARE_CARE_DUE:
            if QuestionKey.REASON_NOT_DONE.value in self._record.answers:
                return self._speak(result, "book", f"{self._ack()} {BOOK_QUESTION}")
            return self._speak(result, "reason", f"{self._ack()} {REASON_QUESTION}")
        if key == QuestionKey.REASON_NOT_DONE:
            if claims_done(quote):
                done = self.record_care_already_completed(quote)
                if done.get("recorded"):
                    return {**result, **done}
            barriers = stated_barriers(quote)
            if barriers:
                return {**result, **self.record_barriers(barriers, quote)}
            return self._speak(result, "book", f"{self._ack()} {BOOK_QUESTION}")
        if key == QuestionKey.NEEDS_REMINDER and self._record.appointment:
            if self._record.barriers and not self._record.has_escalation(EscalationReason.BARRIER_SUPPORT):
                about = " and ".join(_BARRIER_WORDS[barrier] for barrier in self._record.barriers)
                return self._speak(result, "barrier_help", f"Got it. One more thing: you mentioned {about}. Would "
                                                           f"you like someone from our team to help with that too?")
            return self._speak(result, "close", self._thanks_goodbye(), end=True)
        return result

    def repeated_question(self, reply: str) -> tuple[str, str] | None:
        """The agent's reply asks again something the patient already answered: (the question, their answer).
        After verification only; a patient asking 'sorry, what?' may of course be asked again."""
        if not self._record.identity_verified:
            return None
        sentences = [part for part in re.split(r"(?<=[.!?])\s+", (reply or "").strip()) if part]
        question = next((s for s in reversed(sentences) if s.endswith("?")), "")
        if not question:
            return None
        for key, asks in _ASKS_AGAIN.items():
            if not asks.search(question.lower()):
                continue
            saved = self._record.answer_words.get(key.value)
            if saved:
                return question, saved
            previous = pending_question(self._record.transcript)
            latest = self._evidence.latest_patient_line()
            if previous and asks.search(previous.lower()) and latest and not _CLARIFYING.search(latest.lower()):
                return question, latest
            return None
        return None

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
        return self._speak({"recorded": True, "next": "Thank them, say the care team will update their records, say "
                                                      "goodbye, then call end_call."},
                           "already_done", ALREADY_DONE_GOODBYE, end=True)

    def record_barriers(self, barriers: list[str], patient_words: str = "") -> dict:
        if not self._evidence.find(patient_words):
            return {"error": "not_said_by_patient", "recorded": [],
                    "next": "Don't mention this to the patient. Only record barriers they said, in their own "
                            "words."}
        known = {barrier.value for barrier in Barrier}
        valid = [Barrier(b) for b in barriers if b in known]
        self._record.add_barriers(valid, patient_words)
        result = {"recorded": [b.value for b in valid],
                  "next": "Acknowledge it kindly, then ask whether booking a time that suits them would let them "
                          "get it done. If yes, find slots and book. Only if a booking wouldn't help, note it and "
                          "escalate_to_human(reason='barrier_support') so someone from the team contacts them."}
        if not self._exact:
            return result
        if Barrier.LANGUAGE in valid:          # English only: a care navigator calls back, the call ends
            self._record.add_escalation(EscalationReason.BARRIER_SUPPORT, "needs another language",
                                        patient_words=patient_words)
            self._record.disposition = Disposition.ESCALATED
            return self._speak(result, "language", ENGLISH_ONLY_GOODBYE, end=True)
        if valid:
            return self._speak(result, "barrier", BARRIER_QUESTION)
        return self._speak(result, "book", f"{self._ack()} {BOOK_QUESTION}")   # "busy", "forgot": not a barrier

    # ------------------------------------------------------------------ scheduling
    def find_appointment_slots(self, date: str = "", time_of_day: str = "any", dates: list[str] | None = None) -> dict:
        """Concrete availability, never "mornings or afternoons?". Every offer comes back with its exact line in
        "say" (the day is always named, e.g. "Friday the 27th"), and the chat shows it as buttons (`choices`).

        No day asked: the next two open days. Days asked (`date`, or several in `dates`): the open times of the
        one that is open, saying which asked days are full; or, when none is open, the nearest open days.
        `time_of_day` is accepted for older callers and ignored.
        """
        existing = self._already_booked()
        if existing:
            return existing
        now = self._clock()
        asked = sorted({day for day in (_parse_day(text) for text in [date, *(dates or [])]) if day})
        # The day follows the patient's own words among the days offered, not the date the model chose.
        said = self._patients_day() if asked else None
        if isinstance(said, date_type) and said not in asked:
            asked = [said]
        # A day the patient names is looked up even after the campaign's last day: the visit can be
        # later than the calls. Without one, the offers stay inside the campaign's days.
        through = asked[-1] if asked else None
        slots = self._scheduler.find_slots(self._care_gap, now=now, time_of_day=TimeOfDay.ANY,
                                           limit=_ALL_SLOTS, zone=self._zone_name, through=through)
        by_day: dict[date_type, list[AppointmentSlot]] = {}
        for slot in slots:
            by_day.setdefault(slot.local_start(self._zone_name).date(), []).append(slot)
        if not by_day:
            self.choices = []
            return self._no_slots()
        open_days = list(by_day)
        if isinstance(said, tuple) and all(day in by_day for day in said):
            dated, named = said      # "Tuesday the third" when the 3rd is a Thursday: ask, never guess
            return self._offer_days([dated, named], by_day,
                                    say=f"Just to check: the {_ordinal_day(dated.day)} is a {dated:%A}, so did "
                                        f"you mean {_day_name(dated)} or {_day_name(named)}?")
        if not asked:
            return self._offer_days(open_days[:_DATES_OFFERED], by_day)
        open_asked = [day for day in asked if day in by_day]
        full = [day for day in asked if day not in by_day]
        if len(open_asked) == 1:
            prefix = f"{_or_days(full)} {'is' if len(full) == 1 else 'are'} fully booked. " if full else ""
            return self._offer_times(open_asked[0], by_day[open_asked[0]], prefix)
        if open_asked:
            both = "both" if len(open_asked) == 2 else "all"
            return self._offer_days(open_asked, by_day,
                                    say=f"{_and_days(open_asked)} {both} have open times. Which one works for you?")
        nearest = [day for day in open_days if day > asked[0]][:_DATES_OFFERED] or open_days[-_DATES_OFFERED:]
        if len(nearest) == 1:
            say = (f"There are no open times on {_or_days(asked)}. The nearest open day is {_day_name(nearest[0])}. "
                   f"Does that day work for you?")
        else:
            say = (f"There are no open times on {_or_days(asked)}. The nearest open days are {_and_days(nearest)}. "
                   f"Which one works for you?")
        return self._offer_days(nearest, by_day, say=say)

    def _offer_days(self, days: list[date_type], by_day: dict[date_type, list[AppointmentSlot]],
                    say: str = "") -> dict:
        self._offered_days = list(days)
        self._days_offered_at = len(self._record.transcript)   # the patient's pick comes after this
        listed = [{"date": day.isoformat(), "spoken": _day_name(day),
                   "availability": availability_words(len(by_day[day]))} for day in days]
        self.choices = [Choice(f"{day.day} {day:%b}: {_slots(len(by_day[day]))}", _day_words(day), "date")
                        for day in days]
        if not say:
            if self._shows_buttons:      # chat: the days are buttons, so the line just names them
                named = [_day_name(day) for day in days]
            else:                        # a call: how busy each day is, in words, never a count
                named = [f"{_day_name(day)}, with {availability_words(len(by_day[day]))}" for day in days]
            if len(named) == 1:
                say = f"The next open day is {named[0]}. Does that day work for you?"
            else:
                joiner = " and " if self._shows_buttons else ", and "
                say = f"The next open days are {joiner.join(named)}. Which one works for you?"
        return {"available": True, "dates": listed, "say": say,
                "next": "Never say a number of slots, and never ask about mornings or afternoons. When they choose "
                        "a day, call find_appointment_slots with that date. If they ask for other days, call it with "
                        "those days in dates."}

    def _offer_times(self, day: date_type, day_slots: list[AppointmentSlot], prefix: str = "") -> dict:
        self._offered_slots.update({slot.slot_id: slot for slot in day_slots})
        self._offered_times = day_slots
        self._times_offered_at = len(self._record.transcript)  # the patient's pick comes after this
        self.choices = [Choice(_clock(slot.local_start(self._zone_name)), _clock(slot.local_start(self._zone_name)),
                               "time") for slot in day_slots]
        options = [{"slot_id": slot.slot_id, "time": _clock(slot.local_start(self._zone_name)),
                    "description": slot.spoken(self._zone_name)} for slot in day_slots]
        result = {"available": True, "date": day.isoformat(), "spoken_date": _day_name(day), "options": options,
                  "next": "When they choose a time, say: \"Just to confirm: <day and date> at <time>. Shall I book "
                          "it?\" Only after a clear yes, call book_appointment with its slot_id. If they ask for "
                          "another day, call find_appointment_slots with that day."}
        if self._shows_buttons:
            result["say"] = f"{prefix}Here are the open times on {_day_name(day)}. Which one would you like?"
            return result
        suggested = spread_out(day_slots)
        words = [spoken_time(slot.local_start(self._zone_name)) for slot in suggested]
        listed = words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" or {words[-1]}"
        others = ", and a few other times too" if len(day_slots) > len(suggested) else ""
        result["suggested"] = [_clock(slot.local_start(self._zone_name)) for slot in suggested]
        result["say"] = f"{prefix}On {_day_name(day)} I have {listed}{others}. Which would you like?"
        return result

    def _already_booked(self) -> dict | None:
        """This care gap already has a visit booked outside this call (e.g. staff booked it while we talked):
        nothing to book, and the patient is told when it is."""
        lookup = getattr(self._scheduler, "existing_appointment", None)
        existing = lookup() if lookup else None
        if existing is None or self._record.appointment:
            return None
        return self._already_booked_result(existing)

    def _already_booked_result(self, existing: AppointmentSlot | None) -> dict:
        self._record.existing_appointment = existing
        self._record.disposition = Disposition.APPOINTMENT_SCHEDULED
        self.choices = []
        when = existing.spoken(self._zone_name) if existing else "the time our team booked"
        return self._ending({"error": "already_booked",
                             "say": f"Good news, it looks like you already have this booked for {when}, so you're "
                                    f"all set.",
                             "next": "Then thank them, say goodbye and call end_call. Do not offer times or book "
                                     "again."})

    def picked_time(self, patient_text: str) -> bool:
        """The patient just chose one of the times offered (so the chat can show Confirm / Choose again)."""
        from app.conversation.nodes.picking import pick_time

        times = [slot.local_start(self._zone_name) for slot in self._offered_times]
        return bool(times) and pick_time(patient_text, times) is not None

    def take_forced_line(self) -> tuple[str, bool] | None:
        line, self.forced_line = self.forced_line, None
        return line

    def take_choices(self) -> list[Choice]:
        """The buttons for the line the agent just said (shown once)."""
        choices, self.choices = self.choices, []
        return choices

    def _no_slots(self) -> dict:
        """No free appointment at all (capacity used up): the scheduling team calls the patient back."""
        self._record.no_capacity = True
        self._record.disposition = Disposition.CALLBACK_REQUESTED
        return self._ending({"available": False,
                             "say": "I'm sorry, there aren't any open appointments right now. Someone from our "
                                    "scheduling team will call you as soon as a time opens up.",
                             "next": "Then thank them, say goodbye and call end_call."})

    def _patients_day(self) -> date_type | tuple[date_type, date_type] | None:
        """The day the PATIENT chose among the days offered, from their latest words since then; or
        (the dated day, the named weekday) when those disagree ('Tuesday the third' and the 3rd is a
        Thursday). None when they named none of the offered days."""
        from app.conversation.nodes.picking import day_conflict, pick_day

        if not self._offered_days:
            return None
        said = [entry.text for entry in self._record.transcript[self._days_offered_at:]
                if entry.speaker == Speaker.PATIENT]
        for text in reversed(said):
            conflict = day_conflict(text, self._offered_days)
            if conflict:
                return conflict
            index = pick_day(text, self._offered_days)
            if index is not None:
                return self._offered_days[index]
        return None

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
        # What is booked follows the patient's own words, never the id the model copied: with many
        # times on offer, the model can pass the wrong one (the patient chose 11:00, 9:30 was booked).
        # When their words name no offered time, nothing is booked and they are asked which one.
        chosen = self._patients_choice()
        if chosen is None:
            only = self._offered_times[0] if len(self._offered_times) == 1 else None
            if only is None or only.slot_id != slot_id:
                return {"error": "time_not_chosen_by_patient", "booked": False,
                        "say": "Which of those times would you like?",
                        "next": "Nothing is booked. Ask which of the offered times they would like, and book "
                                "only a time the patient says themselves."}
            chosen = only
        corrected_from = None
        if chosen.slot_id != slot_id:
            corrected_from, slot_id = slot_id, chosen.slot_id
        current = self._record.appointment
        if current and current.slot_id == slot_id:          # asked twice for the same slot: it IS booked
            return {"booked": True, "already_booked": True, "description": current.spoken(self._zone_name),
                    "next": "It is already booked: do not book it again. Read back this date, time and place."}
        if slot_id not in self._offered_slots:
            return {"error": "Only a slot_id returned by find_appointment_slots can be booked."}
        try:
            booked = self._scheduler.book(slot_id, self._patient.patient_token, self._call_id, self._clock())
        except AlreadyBookedError as error:
            return self._already_booked_result(error.existing)
        except SlotUnavailableError:
            taken = self._offered_slots.pop(slot_id, None)
            result = {"error": "slot_taken", "say": "Oh, I'm sorry, someone just took that time.",
                      "next": "Then call find_appointment_slots again and offer the days it gives."}
            if self._exact and taken is not None:     # the code offers what's left that day straight away
                offer = self.find_appointment_slots(date=taken.local_start(self._zone_name).date().isoformat())
                return {**offer, "error": "slot_taken", "say": f"{result['say']} {offer.get('say', '')}".strip()}
            return result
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
        # No reminder question: the day-before reminder goes out for every booked visit anyway.
        help_with = ""
        if self._record.barriers and not self._record.has_escalation(EscalationReason.BARRIER_SUPPORT):
            help_with = " and ".join(_BARRIER_WORDS[barrier] for barrier in self._record.barriers)
        result = {"booked": True, "description": booked.spoken(self._zone_name),
                  "next": "Read back exactly this date, time and place. Do not ask about reminders. "
                          + (f"Then ask once if they'd like someone from our team to help with {help_with} too. "
                             if help_with else "")
                          + "Then thank them, say goodbye and call end_call."}
        if changed_from:
            result["changed_from"] = changed_from
            result["next"] = f"Their booking was CHANGED from {changed_from}; that slot is released. " + result["next"]
        changed = "Okay, I've changed it. " if changed_from else ""
        booked_line = f"{changed}You're all set for {booked.spoken(self._zone_name)}."
        if help_with:
            return self._speak(result, "barrier_help", f"{booked_line} One more thing: you mentioned {help_with}. "
                                                       f"Would you like someone from our team to help with that too?")
        return self._speak(result, f"booked:{booked.slot_id}", f"{booked_line} {self._thanks_goodbye()}", end=True)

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
            return self._speak({"scheduled": True, "callback_time": _spoken(result.requested),
                                "next": "Confirm this callback day and time to them, thank them, say goodbye, then "
                                        "call end_call."},
                               "callback", f"We'll call you back on {_spoken(result.requested)}. Thanks, goodbye.",
                               end=True)
        we_can_call = self._callback_hours.spoken()
        self._offered_callbacks = list(result.alternatives)       # the patient may simply say "yes, that one"
        if not keep_requested_time:
            alternatives = [_spoken(moment) for moment in result.alternatives]
            offer = (f" I could call you on {' or '.join(alternatives)}." if alternatives else "")
            answer = {"scheduled": False, "outside_callback_hours": True,
                      "requested_time": _spoken(result.requested), "we_can_call": we_can_call,
                      "alternatives": alternatives,
                      "next": f"Do NOT confirm their time. Kindly explain that the clinic can only call back "
                              f"{we_can_call}, and offer the alternatives. When they pick a time, call "
                              f"request_callback again with it. If they still want their own time, call "
                              f"request_callback again with the same words and keep_requested_time=true."}
            return self._speak(answer, f"callback_hours:{_spoken(result.requested)}",
                               f"I'm sorry, our team can only call back {we_can_call}.{offer} Which would suit you?")
        self._save_callback(preferred_time, result.requested, result.resolved_by, reason, outside_callback_hours=True)
        return self._speak({"scheduled": False, "handed_to_care_team": True,
                            "requested_time": _spoken(result.requested),
                            "next": "Tell them a member of the care team will contact them to arrange a call at "
                                    "that time. Thank them, say goodbye, then call end_call."},
                           "callback_by_team", f"{self._messages.callback_arranged_by_team()} Thanks, goodbye.",
                           end=True)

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
        line = (OPT_OUT_GOODBYE if do_not_contact else
                f"That's completely fine. If you change your mind, just call our care team at "
                f"{self._care_team_phone}. Take care, goodbye.")
        return self._speak({"recorded": True, "next": "Acknowledge politely without trying to persuade them, say "
                                                      "goodbye, then call end_call."}, "refusal", line, end=True)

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
        # The safety monitor may already have answered this (and said its fixed line): never say it twice.
        already_answered = self._record.has_escalation(escalation_reason)
        self._record.add_escalation(escalation_reason, note, patient_words=patient_words if said else None)

        if escalation_reason == EscalationReason.CLINICAL_QUESTION:
            # A question for a nurse never ends the call: the nurse calls back, and the agent carries on. The code
            # says the fixed nurse line (the model's own wording was muddled and promised to "connect" them).
            if not already_answered:
                self.forced_line = (self._messages.nurse_will_call(pending_question(self._record.transcript)),
                                    False)
            return {"recorded": True, "next": "The patient has been told a nurse will call them back. Don't say it "
                                              "again: carry on where you were."}
        if escalation_reason == EscalationReason.SAFETY_CONCERN:
            # An emergency the model spotted: always the fixed emergency line, and the call ends.
            self._record.disposition = Disposition.ESCALATED
            if not already_answered:
                self.forced_line = (self._messages.emergency(), True)
            return {"recorded": True, "next": "The patient has been told to call the emergency number. Say nothing "
                                              "more."}
        if escalation_reason == EscalationReason.BARRIER_SUPPORT:
            first = self._patient.first_name
            if self._record.appointment:          # they booked anyway: the barrier didn't stop them
                return self._speak({"recorded": True, "next": "They are booked; just close the call warmly."},
                                   "barrier_help_yes", f"Okay, someone from our team will call you to help with "
                                                       f"that. Thanks so much, {first}. Take care, goodbye.",
                                   end=True)
            self._record.disposition = Disposition.ESCALATED
            line = (ENGLISH_ONLY_GOODBYE if Barrier.LANGUAGE in self._record.barriers else
                    f"I understand. A care navigator from our team will call you to help with that. Thanks so "
                    f"much, {first}. Take care, goodbye.")
            return self._speak({"recorded": True, "next": "Tell them a care navigator from the team will call them "
                                                          "to help with this. Do not offer anything else. Thank "
                                                          "them, say goodbye, then call end_call."},
                               "navigator", line, end=True)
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
        result = {"recorded": True, "next": "Follow the SAFETY RULES for this situation, then call end_call."}
        if escalation_reason == EscalationReason.UNRESOLVED_CONVERSATION:
            return self._speak(result, "stuck", STUCK_GOODBYE, end=True)
        return result

    # ------------------------------------------------------------------ voice calls: the code's own lines
    def _speak(self, result: dict, step: str, line: str, *, end: bool = False) -> dict:
        """Voice call: the code says `line` itself (`say`). A question is asked once per call; `end`: the call
        ends after the line. A chat leaves the wording to the model (its replies are filtered as text)."""
        if not self._exact or (step in self._steps_said and not end):
            return result
        self._steps_said.add(step)
        result["say"] = line
        if end:
            self.pending_control = self.pending_control or CallControl.HANG_UP
        else:
            self._last_step, self._last_step_line = step, line
        return result

    def _ending(self, result: dict) -> dict:
        """Voice call: this result's line is the last of the call (with a goodbye)."""
        if self._exact and result.get("say"):
            if not _GOODBYE.search(result["say"]):
                result["say"] = f"{result['say']} {self._thanks_goodbye()}"
            self.pending_control = self.pending_control or CallControl.HANG_UP
        return result

    def _thanks_goodbye(self) -> str:
        return f"Thanks so much, {self._patient.first_name}. Take care, goodbye."

    def _ack(self) -> str:
        ack = _ACKS[self._acks % len(_ACKS)]
        self._acks += 1
        return ack

    def flow_gate(self, text: str) -> tuple[str, bool, str] | None:
        """Voice call: the patient's answer to one of the code's yes/no questions, answered by the CODE
        (line, end_call, note for the model), so the call always takes the right action:
          "Would you like me to book it?"   yes -> the open days | busy, later -> when to call back
          "...would you be able to make it?" yes -> the open days | no -> a care navigator (Worklist), goodbye
          (booked) "...help with that too?"  yes -> a care navigator (Worklist), goodbye | no -> goodbye
        Anything else (a question, "maybe", a refusal) is left to the model."""
        step = self._last_step
        if not self._exact or not self._record.identity_verified or self.pending_control:
            return None
        lowered = text.lower()
        answer = yes_or_no(text)
        if step == "barrier_help" and self._record.appointment:
            if answer == "yes":
                result = self.escalate_to_human("barrier_support", patient_words=text, details=", ".join(
                    barrier.value for barrier in self._record.barriers) or "barrier")
            elif answer == "no":
                result = self._speak({}, "close", self._thanks_goodbye(), end=True)
            else:
                return None
            return (result["say"], True, "The call is ending. Say nothing.") if result.get("say") else None
        if step not in ("book", "barrier") or self._record.appointment:
            return None
        if step == "book" and _NOT_NOW.search(lowered):
            self._steps_said.add("callback_question")
            self._last_step, self._last_step_line = "callback_question", CALLBACK_QUESTION
            return (CALLBACK_QUESTION, False,
                    "When they name a day or time, call request_callback with their words and your best guess as "
                    "preferred_datetime_iso.")
        if answer == "yes":
            offer = self.find_appointment_slots()
            if not offer.get("say"):
                return None
            return offer["say"], self.pending_control is not None, offer.get("next", "")
        if step == "barrier" and answer == "no":
            details = ", ".join(barrier.value for barrier in self._record.barriers) or "barrier"
            result = self.escalate_to_human("barrier_support", details=details, patient_words=text)
            if not result.get("say"):
                return None
            return result["say"], True, "The call is ending. Say nothing."
        return None

    def end_call(self) -> dict:
        if self.pending_control is None:
            self.pending_control = CallControl.HANG_UP
        return {"ok": True}


def _spoken(moment: datetime) -> str:
    """'Wednesday, November 18th at 5 in the evening'."""
    return spoken_moment(moment)
