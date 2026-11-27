"""The appointment interface the agent's tools book through.

The voice-agent project kept its own SQLite slot table here. In this app the slots and
appointments live in Folder 1's tables, so the implementation is
`app.conversation.live.realtime_engine.AppointmentBook`, which books through
`app.outreach.appointments` (the same code the staff screens and the scripted agent use).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from app.voice_agent.domain import AppointmentSlot, CareGap, TimeOfDay


class SlotUnavailableError(Exception):
    """The slot was booked by someone else in the meantime."""


class AlreadyBookedError(SlotUnavailableError):
    """This care gap already has an active appointment (e.g. staff booked it during the call)."""

    def __init__(self, existing: AppointmentSlot | None) -> None:
        super().__init__("This care gap already has an appointment")
        self.existing = existing


class AppointmentScheduler(Protocol):
    def find_slots(self, care_gap: CareGap, *, now: datetime, time_of_day: TimeOfDay = TimeOfDay.ANY,
                   limit: int | None = None, zone: str | None = None,
                   through: date | None = None) -> list[AppointmentSlot]:
        """Free slots in the campaign's days. `through`: the patient asked for a later day, so look up
        to that day too (a visit may fall after the campaign's last calling day)."""
        ...
    def release(self, slot_id: str, patient_token: str, call_id: str) -> None: ...
    def book(self, slot_id: str, patient_token: str, call_id: str, now: datetime) -> AppointmentSlot: ...
    def existing_appointment(self) -> AppointmentSlot | None:
        """An active visit for this care gap that was NOT booked in this call (None if there is none)."""
        ...
