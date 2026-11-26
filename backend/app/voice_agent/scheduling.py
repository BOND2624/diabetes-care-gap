"""The appointment interface the agent's tools book through.

The voice-agent project kept its own SQLite slot table here. In this app the slots and
appointments live in Folder 1's tables, so the implementation is
`app.conversation.engines.realtime.AppointmentBook`, which books through
`app.outreach.appointments` (the same code the staff screens and the scripted agent use).
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.voice_agent.domain import AppointmentSlot, CareGap, TimeOfDay


class SlotUnavailableError(Exception):
    """The slot was booked by someone else in the meantime."""


class AppointmentScheduler(Protocol):
    def find_slots(self, care_gap: CareGap, *, now: datetime, time_of_day: TimeOfDay = TimeOfDay.ANY,
                   limit: int | None = None, zone: str | None = None) -> list[AppointmentSlot]: ...
    def release(self, slot_id: str, patient_token: str, call_id: str) -> None: ...
    def book(self, slot_id: str, patient_token: str, call_id: str, now: datetime) -> AppointmentSlot: ...
