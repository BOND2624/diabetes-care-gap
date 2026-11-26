"""Every scripted patient in the pack reaches the outcome it was written for."""

from datetime import date

import pytest

from app.conversation.adapters.mock import MockModelClient, MockScheduler
from app.conversation.orchestrator import handle_turn, human_joined, start_call
from app.conversation.state import CallState, CallStep, PatientContext
from app.conversation.tools import CallTools
from app.outreach.pack import load_pack

# (outcome_status, primary outcome code or "BOOKED", barrier code or None)
EXPECTED = [
    ("appointment_scheduled", "BOOKED", None),
    ("appointment_scheduled", "BOOKED", "BARRIER_TRANSPORTATION"),
    ("callback_requested", "CALLBACK_SCHEDULED", None),
    ("refused", "DECLINED", None),
    ("completed", "SELF_REPORT_PENDING_VERIFICATION", None),
    ("verification_failed", "VERIFICATION_FAILED", None),
    ("escalated", "CLINICAL_ESCALATED", None),
    ("unreachable", "WRONG_NUMBER", None),
    ("appointment_scheduled", "BOOKED", "BARRIER_COST"),
    ("appointment_scheduled", "BOOKED", "BARRIER_SCHEDULING"),
    ("appointment_scheduled", "BOOKED", "BARRIER_MEDICATION_ACCESS"),
    ("appointment_scheduled", "BOOKED", "BARRIER_HEALTH_LITERACY"),
    ("appointment_scheduled", "BOOKED", "BARRIER_LANGUAGE"),
    ("unreachable", "THIRD_PARTY_NO_CONTACT", None),
    ("refused", "DNC", None),
    ("escalated", "TRANSFERRED_HUMAN", None),
    ("escalated", "EMERGENCY_911", None),
    ("escalated", "CRISIS_988", None),
    ("escalated", "CLINICAL_ESCALATED", None),
    ("appointment_scheduled", "BOOKED", None),
    ("refused", "DECLINED", None),
    ("appointment_scheduled", "BOOKED", None),
    ("appointment_scheduled", "BOOKED", None),
    ("escalated", "CLINICAL_ESCALATED", None),
]


def test_catalog_has_at_least_twenty_scenarios() -> None:
    assert len(load_pack().simulated_calls) == len(EXPECTED) >= 20


@pytest.mark.parametrize("index", range(len(EXPECTED)))
def test_scenario_reaches_its_outcome(index: int) -> None:
    pack = load_pack()
    patient = PatientContext(
        patient_token="PT-001",
        first_name="Alex",
        date_of_birth=date(1960, 1, 2),
        zip_code="10001",
        language="en",
        care_gap_code="Eye",
        care_gap_id="gap-1",
    )
    state = CallState(patient=patient)
    tools = CallTools(model=MockModelClient(), scheduler=MockScheduler(), pack=pack)
    start_call(state, tools)
    for line in pack.simulated_calls[index]:
        assert state.step is not CallStep.ENDED, "the script has lines left after the call ended"
        handle_turn(state, line.format(date_of_birth="1960-01-02", zip_code="10001"), tools)
    if state.step is CallStep.AWAITING_HUMAN:
        human_joined(state)

    status, primary, barrier = EXPECTED[index]
    assert state.step is CallStep.ENDED
    assert state.outcome_status.value == status
    codes = [outcome.outcome_code for outcome in state.outcomes]
    headline = next((o.outcome_code for o in state.outcomes if o.is_primary), "BOOKED")
    assert headline == primary
    assert (barrier in codes) if barrier else not any(c.startswith("BARRIER_") for c in codes)
