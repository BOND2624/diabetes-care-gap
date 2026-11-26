"""
End-of-call audit: the last line of defence against a contradictory call record.

The tools already refuse anything the patient did not say and keep one outcome per call. This audit checks
the FINISHED record as a whole, before it is saved: every result must agree with every other result and with
the patient's own words. Any problem becomes a high-priority `record_needs_review` ticket for a person, so a
contradiction is never saved silently.
"""
from __future__ import annotations

from app.voice_agent.call_record import CallRecord
from app.voice_agent.domain import Disposition, EscalationReason
from app.voice_agent.evidence import Evidence, claims_done

# Escalations the patient causes: they must be backed by the patient's words.
PATIENT_DRIVEN_ESCALATIONS = {EscalationReason.CLINICAL_QUESTION, EscalationReason.HUMAN_REQUESTED,
                              EscalationReason.SAFETY_CONCERN, EscalationReason.MENTAL_HEALTH_CRISIS,
                              EscalationReason.BARRIER_SUPPORT}
_OUTCOMES_THAT_ALLOW_A_BOOKING = {Disposition.APPOINTMENT_SCHEDULED, Disposition.ESCALATED}
_OUTCOMES_THAT_ALLOW_OPT_OUT = {Disposition.REFUSED, Disposition.ESCALATED}


def audit_record(record: CallRecord) -> list[str]:
    """Problems with the record (empty = consistent)."""
    evidence = Evidence(lambda: record.transcript)
    result = record.disposition
    problems = []

    # one outcome per call
    if record.appointment and result not in _OUTCOMES_THAT_ALLOW_A_BOOKING:
        problems.append(f"an appointment is booked but the result is '{result}'")
    if result == Disposition.APPOINTMENT_SCHEDULED and not (record.appointment or record.existing_appointment):
        problems.append("the result is 'appointment scheduled' but no appointment is booked")
    if result == Disposition.CALLBACK_REQUESTED and not (record.callback or record.no_capacity):
        problems.append("the result is 'callback requested' but no callback time is recorded")
    if record.appointment and record.callback:
        problems.append("both an appointment and a callback are recorded")

    # identity
    if result == Disposition.FAILED_VERIFICATION and record.identity_verified and not record.contact_invalid:
        problems.append("the result is 'failed verification' but the identity was verified")
    health_facts = record.appointment or record.barrier_notes or record.answers or result == Disposition.COMPLETED
    if health_facts and not record.identity_verified:
        problems.append("health details were recorded without a verified identity")

    # every fact about the patient is backed by their words
    if result == Disposition.COMPLETED and not any(claims_done(line) for line in evidence.patient_lines()):
        problems.append("care is recorded as already done, but the patient never said it was done")
    for key, words in record.answer_words.items():
        if not evidence.find(words):
            problems.append(f"the answer to '{key}' is not in the patient's words")
    for key in record.answers:
        if key not in record.answer_words:
            problems.append(f"the answer to '{key}' has no patient words")
    for note in record.barrier_notes:
        if not evidence.find(note.patient_words):
            problems.append(f"the barrier '{note.barrier.value}' is not in the patient's words")

    # every escalation the PATIENT causes (a clinical question, asking for a person, a safety concern) is backed
    # by their words: no ticket, and no "human review", for something nobody said
    for escalation in record.escalations:
        if escalation.reason in PATIENT_DRIVEN_ESCALATIONS:
            words = record.escalation_words.get(escalation.reason.value)
            if not words or not evidence.find(words):
                problems.append(f"the '{escalation.reason.value}' escalation is not backed by the patient's words")

    # opt-out
    if record.do_not_contact and result not in _OUTCOMES_THAT_ALLOW_OPT_OUT:
        problems.append(f"the patient opted out but the result is '{result}'")
    return problems
