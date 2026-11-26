"""
Builds the conversation summary from recorded facts only.

The summary is generated from structured fields, not by an LLM, so it can
never contain anything the patient did not actually say.
"""
from __future__ import annotations

from enum import StrEnum

from app.voice_agent.domain import (
    AppointmentSlot,
    Barrier,
    CallbackRequest,
    CareGap,
    Disposition,
    Escalation,
    NextAction,
)
from app.voice_agent.zones import LOCAL, as_zone


def build_call_summary(
    *,
    care_gap: CareGap,
    answered: bool,
    identity_verified: bool,
    disposition: Disposition,
    barriers: list[Barrier],
    escalations: list[Escalation],
    appointment: AppointmentSlot | None,
    next_action: NextAction,
    callback: CallbackRequest | None = None,
) -> str:
    parts = [f"Care gap: {_label(care_gap)}."]
    if not answered:
        parts.append("Call was not answered.")
    else:
        parts.append(f"Identity verified: {'yes' if identity_verified else 'no'}.")
    parts.append(f"Disposition: {_label(disposition)}.")
    if barriers:
        parts.append("Patient-stated barriers: " + ", ".join(_label(b) for b in barriers) + ".")
    if appointment:
        parts.append(f"Appointment booked: {appointment.spoken(LOCAL)}.")  # the clinic's clock
    if callback:
        parts.append(f"Callback requested ('{callback.preferred_time}'), scheduled for "
                     f"{callback.callback_at.astimezone(as_zone(LOCAL)):%Y-%m-%d %H:%M}.")
    if escalations:
        parts.append("Escalated for: " + ", ".join(_label(e.reason) for e in escalations) + ".")
    parts.append(f"Next action: {_label(next_action)}.")
    return " ".join(parts)


def _label(value: StrEnum) -> str:
    return value.value.replace("_", " ")
