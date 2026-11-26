"""What the orchestrator remembers during one call."""

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from enum import StrEnum

from app.conversation.adapters.contracts import CallDateOffer, Choice, DateOffer, SlotOffer
from app.outreach.enums import OutcomeStatus, SafetyFlag


class CallStep(StrEnum):
    GREETING = "greeting"
    VERIFICATION = "verification"
    PURPOSE = "purpose"
    QUESTIONNAIRE = "questionnaire"
    BARRIERS = "barriers"
    SLOT_SELECTION = "slot_selection"
    DATE_SELECTION = "date_selection"  # chat: the patient picks one of the next dates
    TIME_SELECTION = "time_selection"  # chat: then one of that day's times
    READ_BACK = "read_back"
    CALLBACK_DATE = "callback_date"  # chat: the patient picks the day of their callback
    CALLBACK_TIME = "callback_time"  # chat: then the time
    AWAITING_HUMAN = "awaiting_human"
    ENDED = "ended"


@dataclass(frozen=True)
class PatientContext:
    patient_token: str
    first_name: str
    date_of_birth: date
    zip_code: str
    language: str
    care_gap_code: str
    care_gap_id: str


@dataclass(frozen=True)
class RecordedOutcome:
    outcome_code: str
    is_primary: bool = False
    links_care_gap: bool = False
    stated_summary: str | None = None
    next_action: str | None = None


@dataclass
class TurnRecord:
    patient_utterance: str | None
    agent_utterance: str
    safety_flag: SafetyFlag = SafetyFlag.NONE


@dataclass
class CallState:
    patient: PatientContext
    step: CallStep = CallStep.GREETING
    failed_verifications: int = 0
    # The greeting: a busy caller was asked once when suits them (never pushed for a date of birth).
    asked_for_better_time: bool = False
    identity_refused: bool = False  # the caller wouldn't give a date of birth once (explained)
    abuse_warned: bool = False  # one warning before a call is ended for abusive language
    unclear_purpose_answers: int = 0
    verified: bool = False
    question_index: int = 0
    answers: dict[str, str] = field(default_factory=dict)
    offered_slots: list[SlotOffer] = field(default_factory=list)
    selected_slot: SlotOffer | None = None
    # A live chat offers concrete dates first (with how many slots each has), then times,
    # then asks to confirm; a batch call reads out a few slots instead.
    pick_date_first: bool = False
    offered_dates: list[DateOffer] = field(default_factory=list)
    chosen_day: date | None = None
    choices: list[Choice] = field(default_factory=list)  # the buttons under the latest line
    # A callback the patient chose from the agent's free call times (chat).
    offered_call_dates: list[CallDateOffer] = field(default_factory=list)
    offered_call_times: list[datetime] = field(default_factory=list)
    chosen_callback_at: datetime | None = None
    # The call reached its time limit: the callback the patient chooses is made by a person.
    time_limited: bool = False
    time_warned: bool = False
    outcomes: list[RecordedOutcome] = field(default_factory=list)
    outcome_status: OutcomeStatus | None = None
    next_action: str = ""
    hold_script_key: str = "hold_for_human"
    turns: list[TurnRecord] = field(default_factory=list)
    turn_latencies_ms: list[float] = field(default_factory=list)  # time to answer each line

    def end_call(self, status: OutcomeStatus, primary_code: str, next_action: str) -> None:
        self.outcomes.append(RecordedOutcome(primary_code, True, next_action=next_action))
        self.outcome_status = status
        self.next_action = next_action
        self.step = CallStep.ENDED

    def hand_off(
        self,
        primary_code: str,
        escalation_code: str,
        next_action: str,
        hold_script_key: str = "hold_for_human",
    ) -> None:
        """The agent stays on the line until a person joins; it never drops a safety call.

        A worse event during the wait becomes the headline, and the earlier one is kept.
        """
        recorded_codes = {outcome.outcome_code for outcome in self.outcomes}
        if primary_code not in recorded_codes:
            self.outcomes = [replace(outcome, is_primary=False) for outcome in self.outcomes]
            self.outcomes.append(RecordedOutcome(escalation_code))
            self.outcomes.append(RecordedOutcome(primary_code, True, next_action=next_action))
        self.outcome_status = OutcomeStatus.ESCALATED
        self.next_action = next_action
        self.hold_script_key = hold_script_key
        self.step = CallStep.AWAITING_HUMAN
