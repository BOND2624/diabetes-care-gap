"""
THE COMMON TELEPHONY CONTRACT.

  our system --place_call()--------------> TelephonyProvider   (SimulatedDialer, TwilioAdapter, ...)
  provider   --on_call_connected(channel)-> CallEventHandler    (our OutreachService)
             --on_call_ended(status)------>

While a call is live, the conversation flows through a `MediaChannel`: a provider-neutral
two-way pipe. The agent reads patient input from it and writes agent output to it, without
knowing whether the other end is a simulated patient (text) or a real phone (audio).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class CallStatus(StrEnum):
    """Provider-neutral final status of a call."""
    COMPLETED = "completed"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"
    CANCELED = "canceled"


class Modality(StrEnum):
    AUDIO = "audio"   # real phone or browser: audio frames in and out
    TEXT = "text"     # simulator: text in and out, same agent and prompt


class AudioFormat(StrEnum):
    """Audio formats the realtime model accepts directly (no conversion needed)."""
    PCMU_8K = "pcmu_8k"      # G.711 mu-law, 8 kHz: telephone quality (Twilio, Edesy after conversion)
    PCM16_24K = "pcm16_24k"  # 16-bit PCM, 24 kHz: much clearer (browser calls)


@dataclass(frozen=True)
class CallRequest:
    call_id: str          # our own id, used to match provider events back to the call
    to_number: str
    language: str


# ---- what the patient side can send us ------------------------------------------
@dataclass(frozen=True)
class PatientAudio:
    payload: str          # base64 audio in the channel's `audio_format`


@dataclass(frozen=True)
class PatientText:
    text: str


@dataclass(frozen=True)
class CallClosed:
    """The line closed: patient hung up, line dropped, or we hung up."""


MediaEvent = PatientAudio | PatientText | CallClosed


class MediaChannel(ABC):
    """The live two-way connection for one call."""

    modality: Modality
    audio_format: AudioFormat = AudioFormat.PCMU_8K

    @abstractmethod
    async def receive(self) -> MediaEvent:
        """Wait for the next thing from the patient's side."""

    @abstractmethod
    async def send_agent_audio(self, payload: str) -> None: ...

    @abstractmethod
    async def send_agent_text(self, text: str) -> None: ...

    @abstractmethod
    async def clear_playback(self) -> None:
        """Stop any agent audio still playing (patient interrupted, or a safety override)."""

    async def agent_turn_finished(self) -> None:
        """The agent has finished speaking. Real phones ignore this; the simulator uses it to let the patient reply."""

    async def show_transcript(self, speaker: str, text: str) -> None:
        """A finished line of the conversation. Phones ignore this; the browser shows it as live captions."""

    @abstractmethod
    async def hang_up(self) -> None: ...

    @abstractmethod
    async def transfer_to_human(self) -> None: ...


# ---- the two directions of the contract -------------------------------------------
class TelephonyError(Exception):
    """The provider could not place or handle a call."""


class UnknownCallError(LookupError):
    """Raised by a CallEventHandler when an event arrives for a call id it doesn't know."""


class CallEventHandler(Protocol):
    """What a provider calls back into. Implemented by `OutreachService`."""

    async def on_call_connected(self, call_id: str, channel: MediaChannel) -> None:
        """The patient answered. Runs the whole conversation and returns when it is over."""

    async def on_call_ended(self, call_id: str, status: CallStatus) -> None: ...


class TelephonyProvider(ABC):
    """Base class every phone provider implements."""

    name: str = "abstract"

    def __init__(self) -> None:
        self._event_handler: CallEventHandler | None = None

    def register_event_handler(self, handler: CallEventHandler) -> None:
        self._event_handler = handler

    @property
    def events(self) -> CallEventHandler:
        if self._event_handler is None:
            raise TelephonyError(f"No event handler registered on the {self.name} provider.")
        return self._event_handler

    @abstractmethod
    async def place_call(self, request: CallRequest) -> None:
        """Start an outbound call. Progress is reported through `self.events`."""
