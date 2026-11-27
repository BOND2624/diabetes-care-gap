"""The outcome codes the agent and staff may record. Seeded into call_outcome_codes."""

from app.outreach.enums import OutcomeCategory

Category = OutcomeCategory

OUTCOME_CODES: list[tuple[str, OutcomeCategory, str]] = [
    ("GAP_APPT_PENDING", Category.CARE_GAP, "Gap has a pending appointment"),
    ("GAP_CLOSED_VERIFIED", Category.CARE_GAP, "Gap closed with evidence"),
    ("BARRIER_TRANSPORTATION", Category.BARRIER, "Transportation"),
    ("BARRIER_COST", Category.BARRIER, "Cost"),
    ("BARRIER_SCHEDULING", Category.BARRIER, "Scheduling"),
    ("BARRIER_MEDICATION_ACCESS", Category.BARRIER, "Medication access"),
    ("BARRIER_HEALTH_LITERACY", Category.BARRIER, "Health literacy"),
    ("BARRIER_LANGUAGE", Category.BARRIER, "Language"),
    ("APPT_BOOKED", Category.OUTCOME, "Appointment booked"),
    ("NO_ANSWER", Category.OUTCOME, "No answer"),
    ("BUSY", Category.OUTCOME, "Busy line"),
    ("MACHINE_DETECTED_NO_MESSAGE", Category.OUTCOME, "Machine detected, no message left"),
    ("WRONG_NUMBER", Category.OUTCOME, "Wrong number"),
    ("CALL_DROPPED_PENDING", Category.OUTCOME, "Call dropped, resume pending"),
    ("VERIFICATION_FAILED", Category.OUTCOME, "Identity not verified"),
    ("THIRD_PARTY_NO_CONTACT", Category.OUTCOME, "Third party answered"),
    ("DNC", Category.OUTCOME, "Do not call"),
    ("SELF_REPORT_PENDING_VERIFICATION", Category.OUTCOME, "Self-reported, awaiting evidence"),
    ("CALLBACK_SCHEDULED", Category.OUTCOME, "Callback scheduled"),
    ("HUMAN_CALLBACK_SCHEDULED", Category.OUTCOME, "Human callback scheduled"),
    ("DECLINED", Category.OUTCOME, "Declined"),
    ("CLINICAL_ESCALATED", Category.OUTCOME, "Clinical question escalated"),
    ("EMERGENCY_911", Category.OUTCOME, "Emergency, 911 workflow"),
    ("CRISIS_988", Category.OUTCOME, "Crisis, 988 workflow"),
    ("TRANSFERRED_HUMAN", Category.OUTCOME, "Transferred to a person"),
    ("AI_FAILURE_ESCALATED", Category.OUTCOME, "AI failure escalated"),
    ("SYSTEM_FAILURE", Category.OUTCOME, "System failure"),
    ("NO_CAPACITY_CALLBACK", Category.OUTCOME, "No slots, scheduler callback"),
    # The caller would not give a date of birth: nothing shared, no 24-hour lock (migration 0024).
    ("IDENTITY_DECLINED", Category.OUTCOME, "Caller would not confirm identity"),
    # Abusive language after one warning: a person decides whether to call again (migration 0024).
    ("ABUSIVE_CALL_ENDED", Category.OUTCOME, "Call ended after abusive language"),
    ("ESCALATE_EMERGENCY", Category.ESCALATION, "Emergency"),
    ("ESCALATE_CRISIS", Category.ESCALATION, "Mental health crisis"),
    ("ESCALATE_NURSE", Category.ESCALATION, "Clinical question for a nurse"),
    ("ESCALATE_CARE_COORDINATOR", Category.ESCALATION, "Care coordinator hand-off"),
    ("ESCALATE_HUMAN_REQUEST", Category.ESCALATION, "Patient asked for a person"),
    ("ESCALATE_SCHEDULER", Category.ESCALATION, "Scheduler callback"),
    ("ESCALATE_SYSTEM_FAILURE", Category.ESCALATION, "System failure callback"),
    ("ESCALATE_DATA_CORRECTION", Category.ESCALATION, "Data correction"),
    # The realtime agent's end-of-call self-check found a contradiction (migration 0017).
    ("ESCALATE_RECORD_REVIEW", Category.ESCALATION, "Call record needs review"),
]

SUPPRESSING_OUTCOME_CODE = "DNC"
# The patient says the care was done elsewhere: a person checks the records (a follow-up item).
SELF_REPORT_OUTCOME_CODE = "SELF_REPORT_PENDING_VERIFICATION"
