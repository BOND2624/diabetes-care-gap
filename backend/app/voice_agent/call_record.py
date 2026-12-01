"""
CallRecord: everything known about ONE call while it is happening.

The tools and the safety monitor write into it; the outreach service turns it
into the final `CallOutcome` when the call ends. It is the single source of truth
for the call result. What the model *says* never counts, only what is recorded here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.voice_agent.domain import (
    AppointmentSlot,
    Barrier,
    BarrierNote,
    CallbackRequest,
    Disposition,
    Escalation,
    EscalationReason,
    Speaker,
    TranscriptEntry,
)
from app.voice_agent.guardrails import redact_sensitive


@dataclass
class CallRecord:
    disposition: Disposition | None = None
    identity_verified: bool = False
    contact_invalid: bool = False
    do_not_contact: bool = False
    barrier_notes: list[BarrierNote] = field(default_factory=list)
    escalations: list[Escalation] = field(default_factory=list)
    answers: dict[str, str] = field(default_factory=dict)          # question -> normalized answer (yes / morning ...)
    answer_words: dict[str, str] = field(default_factory=dict)     # question -> the patient's words (checked)
    escalation_words: dict[str, str] = field(default_factory=dict) # reason -> the patient's words behind it
    appointment: AppointmentSlot | None = None
    callback: CallbackRequest | None = None
    # How the call ended before identity was checked: "voicemail", "busy" or "identity_declined".
    greeting_result: str | None = None
    # The call was ended after abusive language (one warning) or a threat: a person decides what next.
    ended_for_abuse: bool = False
    # A visit for this care gap already booked outside this call (e.g. by staff): nothing to book.
    existing_appointment: AppointmentSlot | None = None
    # No free appointment at all: the scheduling team calls the patient back when one opens.
    no_capacity: bool = False
    transcript: list[TranscriptEntry] = field(default_factory=list)
    tools_called: list[str] = field(default_factory=list)
    safety_interventions: list[str] = field(default_factory=list)
    response_times_ms: list[float] = field(default_factory=list)
    token_usage: dict[str, int] = field(default_factory=dict)

    @property
    def barriers(self) -> list[Barrier]:
        return [note.barrier for note in self.barrier_notes]

    def add_transcript(self, speaker: Speaker, text: str) -> None:
        if text.strip():
            self.transcript.append(TranscriptEntry(speaker, redact_sensitive(text.strip())))

    def add_escalation(self, reason: EscalationReason, detail: str, *, patient_words: str | None = None) -> None:
        """One ticket per reason per call. `patient_words`: what the patient said that caused it (required by
        the end-of-call audit for escalations the PATIENT causes: clinical question, person, safety)."""
        if not self.has_escalation(reason):
            self.escalations.append(Escalation(reason, redact_sensitive(detail)))
        if patient_words and reason.value not in self.escalation_words:
            self.escalation_words[reason.value] = redact_sensitive(patient_words)

    def has_escalation(self, reason: EscalationReason) -> bool:
        return any(escalation.reason == reason for escalation in self.escalations)

    def add_barriers(self, barriers: list[Barrier], patient_words: str = "") -> None:
        for barrier in barriers:
            if barrier not in self.barriers:
                self.barrier_notes.append(BarrierNote(barrier, redact_sensitive(patient_words)))

    def add_token_usage(self, usage: dict) -> None:
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            self.token_usage[key] = self.token_usage.get(key, 0) + int(usage.get(key, 0) or 0)
        # The provider's prompt cache: input tokens it did not have to process again.
        cached = (usage.get("input_token_details") or {}).get("cached_tokens")
        self.token_usage["cached_input_tokens"] = (
            self.token_usage.get("cached_input_tokens", 0) + int(cached or 0))
