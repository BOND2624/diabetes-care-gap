"""Provider contracts. Mock (CI/offline) and Azure implementations both satisfy these."""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

CHARS_PER_TOKEN = 4  # rough English average, used only where no provider reports real usage


def estimate_tokens(text: str) -> int:
    """At least one token for any non-empty text."""
    return max(1, len(text) // CHARS_PER_TOKEN) if text else 0


@dataclass
class TokenUsage:
    """Tokens the model client used during one call, summed over every request it made.

    A real provider adds the counts its API returns (`usage.prompt_tokens`,
    `usage.completion_tokens`). A client that cannot measure adds an estimate and says so, and
    one estimated request marks the whole call as estimated.
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    requests: int = 0
    estimated: bool = False

    def add(self, prompt_tokens: int, completion_tokens: int, estimated: bool = False) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.requests += 1
        self.estimated = self.estimated or estimated


class SchedulerUnavailable(Exception):
    """The scheduling system failed or timed out: no booking may be promised."""


class SlotTaken(Exception):
    """Someone else took the slot after it was offered."""


@dataclass(frozen=True)
class SlotOffer:
    slot_id: str
    spoken_text: str  # day, date and time (and place, on a call), ready to read back
    starts_at: datetime | None = None  # local start, when the scheduler knows it


@dataclass(frozen=True)
class DateOffer:
    """One day with free slots for the visit: the chat offers days first, then their times."""

    day: date
    slots: list[SlotOffer] = field(default_factory=list)


@dataclass(frozen=True)
class Choice:
    """A button the chat shows under the agent's line. Choosing it sends `value` as the
    patient's words, so a click and a typed answer go through exactly the same agent."""

    label: str
    value: str
    kind: str  # date, time, confirm, call_date, call_time


@dataclass(frozen=True)
class CallDateOffer:
    """One day with free places in the agent's call calendar, for a callback: `free` is how
    many 10-minute call slots are free that whole day; `times` the first few offered as buttons."""

    day: date
    times: list[datetime] = field(default_factory=list)
    free: int = 0  # 0: not counted, use len(times)

    @property
    def free_count(self) -> int:
        return self.free or len(self.times)


class CallPlanner(Protocol):
    """The agent's call calendar, for a callback the patient chooses during a live chat."""

    def next_call_dates(self, limit: int = 2) -> list[CallDateOffer]: ...
    def names_a_time(self, utterance: str) -> bool: ...  # "tomorrow at 5 pm" names one


class Dialer(Protocol):
    def start_call(self, outreach_job_id: str) -> str: ...  # returns a CallResult value


class ModelClient(Protocol):
    usage: TokenUsage  # one client per call, so this is that call's usage

    def extract(self, utterance: str, schema_name: str) -> dict[str, str]: ...


class ReminderFailed(Exception):
    """The provider could not deliver the reminder: it is tried again on the next run."""


class ReminderSender(Protocol):
    """Provider-neutral: an SMS gateway or an automated call (Twilio, Webex or equivalent)."""

    def send(self, patient_token: str, phone_number: str, channel: str, message: str) -> None: ...


class Scheduler(Protocol):
    def list_slots(self, care_gap_code: str) -> list[SlotOffer]: ...
    # The next days with free slots, each with every free time that day (the chat's offer).
    def next_dates(self, care_gap_code: str, limit: int = 2) -> list[DateOffer]: ...
    def book(self, slot_id: str, patient_token: str) -> str: ...  # returns a confirmation id


class VoiceAgent(Protocol):
    def transfer_to_person(self, live_call_id: str, target_name: str) -> None: ...
    def end_call(self, live_call_id: str) -> None: ...


class ContentSearch(Protocol):
    def find_approved(self, query: str) -> list[str]: ...
