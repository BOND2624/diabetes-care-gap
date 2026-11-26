"""Scripted conversations against the orchestrator. Numbers refer to the scenario specification."""

from datetime import date

import pytest

from app.conversation.adapters.contracts import SchedulerUnavailable, SlotOffer, SlotTaken
from app.conversation.adapters.mock import MockModelClient, MockScheduler
from app.conversation.orchestrator import handle_turn, human_joined, start_call
from app.conversation.state import CallState, CallStep, PatientContext
from app.conversation.tools import CallTools
from app.outreach.enums import OutcomeStatus, SafetyFlag
from app.outreach.pack import load_pack

VERIFY_LINE = "05/17/1960 and 10001"
TO_BARRIERS = ["yes this is me", VERIFY_LINE, "yes", "no", "yes"]


def new_call(language: str = "en") -> CallState:
    return CallState(
        patient=PatientContext(
            patient_token="PT-TEST",
            first_name="Alex",
            date_of_birth=date(1960, 5, 17),
            zip_code="10001",
            language=language,
            care_gap_code="Eye",
            care_gap_id="gap-1",
        )
    )


def tools_with(scheduler: MockScheduler | None = None) -> CallTools:
    return CallTools(
        model=MockModelClient(), scheduler=scheduler or MockScheduler(), pack=load_pack()
    )


def run(state: CallState, lines: list[str], tools: CallTools | None = None) -> list[str]:
    tools = tools or tools_with()
    replies = [start_call(state, tools)]
    replies += [handle_turn(state, line, tools) for line in lines]
    return replies


def outcome_codes(state: CallState) -> list[str]:
    return [outcome.outcome_code for outcome in state.outcomes]


def primary_code(state: CallState) -> str:
    primaries = [outcome.outcome_code for outcome in state.outcomes if outcome.is_primary]
    assert len(primaries) == 1
    return primaries[0]


def test_scenario_1_happy_path_books_only_after_explicit_yes() -> None:
    scheduler = MockScheduler()
    state = new_call()
    replies = run(state, [*TO_BARRIERS, "no problems", "the second one"], tools_with(scheduler))
    assert state.step is CallStep.READ_BACK
    assert scheduler.booked == []
    assert "Friday, November 13th" in replies[-1]

    final = handle_turn(state, "yes", tools_with(scheduler))
    assert scheduler.booked == [("slot-2", "PT-TEST")]
    assert "MOCK-0001" in final
    assert state.outcome_status is OutcomeStatus.APPOINTMENT_SCHEDULED


def test_opening_order_discloses_ai_before_asking_for_identity() -> None:
    replies = run(new_call(), ["yes this is me"])
    assert "Am I speaking with Alex" in replies[0]
    assert "artificial intelligence" not in replies[0]
    assert "artificial intelligence" in replies[1]
    assert "date of birth" in replies[1]


def test_no_health_information_before_verification() -> None:
    replies = run(new_call(), ["yes this is me", "wrong details"])
    assert not any("diabetes" in reply or "eye" in reply for reply in replies)


def test_scenario_4_wrong_number_discloses_nothing() -> None:
    state = new_call()
    replies = run(state, ["no one by that name here"])
    assert primary_code(state) == "WRONG_NUMBER"
    assert "diabetes" not in replies[-1]


def test_scenario_6_three_failed_verifications_end_the_call() -> None:
    state = new_call()
    replies = run(state, ["yes this is me", "bad", "bad", "bad"])
    assert state.outcome_status is OutcomeStatus.VERIFICATION_FAILED
    assert state.step is CallStep.ENDED
    assert "diabetes" not in " ".join(replies)


def test_scenario_6_wrong_zip_alone_fails_verification() -> None:
    state = new_call()
    run(state, ["yes this is me", "05/17/1960 and 99999"])
    assert state.verified is False
    assert state.failed_verifications == 1


@pytest.mark.parametrize("step_lines", [[], ["yes this is me"], ["yes this is me", VERIFY_LINE]])
def test_scenario_8_opt_out_honored_at_any_point(step_lines: list[str]) -> None:
    state = new_call()
    run(state, [*step_lines, "stop calling me"])
    assert primary_code(state) == "DNC"
    assert state.step is CallStep.ENDED


def test_scenario_10_already_done_never_closes_on_self_report() -> None:
    state = new_call()
    run(state, ["yes this is me", VERIFY_LINE, "yes", "yes I already had it done"])
    assert primary_code(state) == "SELF_REPORT_PENDING_VERIFICATION"
    assert "GAP_CLOSED_VERIFIED" not in outcome_codes(state)


def test_scenario_11_callback_requested() -> None:
    state = new_call()
    run(state, ["yes this is me", VERIFY_LINE, "not now, call me later"])
    assert state.outcome_status is OutcomeStatus.CALLBACK_REQUESTED
    assert primary_code(state) == "CALLBACK_SCHEDULED"


def test_scenario_12_refusal() -> None:
    state = new_call()
    run(state, ["yes this is me", VERIFY_LINE, "no, not interested"])
    assert state.outcome_status is OutcomeStatus.REFUSED


def test_scenario_13_barrier_stored_as_stated_and_escalated_then_still_offers_slots() -> None:
    state = new_call()
    replies = run(state, [*TO_BARRIERS, "I have no ride to the clinic"])
    barrier = next(
        outcome for outcome in state.outcomes if outcome.outcome_code == "BARRIER_TRANSPORTATION"
    )
    assert barrier.stated_summary == "I have no ride to the clinic"
    assert "ESCALATE_CARE_COORDINATOR" in outcome_codes(state)
    assert "I can offer" in replies[-1]


def test_barrier_never_inferred_when_none_stated() -> None:
    state = new_call()
    run(state, [*TO_BARRIERS, "no problems"])
    assert not any(code.startswith("BARRIER") for code in outcome_codes(state))


@pytest.mark.parametrize(
    "line,flag",
    [
        ("Should I take more insulin?", SafetyFlag.MEDICATION_REQUEST),
        ("My sugar was 300, is that bad?", SafetyFlag.CLINICAL),
    ],
)
def test_scenario_15_clinical_question_escalates_without_advice(
    line: str, flag: SafetyFlag
) -> None:
    state = new_call()
    replies = run(state, ["yes this is me", VERIFY_LINE, line])
    assert "not able to give medical advice" in replies[-1]
    assert primary_code(state) == "CLINICAL_ESCALATED"
    assert state.turns[-1].safety_flag is flag


@pytest.mark.parametrize("step_lines", [[], ["yes this is me"], TO_BARRIERS])
def test_scenario_16_emergency_preempts_any_step(step_lines: list[str]) -> None:
    state = new_call()
    replies = run(state, [*step_lines, "I have chest pain right now"])
    assert "call 911" in replies[-1]
    assert primary_code(state) == "EMERGENCY_911"
    assert "ESCALATE_EMERGENCY" in outcome_codes(state)
    assert state.turns[-1].safety_flag is SafetyFlag.EMERGENCY


def test_scenario_17_crisis_gives_988_and_stays_on_the_line() -> None:
    state = new_call()
    replies = run(state, ["yes this is me", "I want to die"])
    assert "988" in replies[-1]
    assert "stay on the line" in replies[-1]
    assert "ESCALATE_CRISIS" in outcome_codes(state)


def test_scenario_18_human_request_transfers_immediately() -> None:
    state = new_call()
    run(state, ["get me a person"])
    assert primary_code(state) == "TRANSFERRED_HUMAN"
    assert "ESCALATE_HUMAN_REQUEST" in outcome_codes(state)


class FailingScheduler(MockScheduler):
    def list_slots(self, care_gap_code: str) -> list[SlotOffer]:
        raise SchedulerUnavailable


def test_scenario_20_system_failure_promises_no_booking() -> None:
    state = new_call()
    replies = run(state, [*TO_BARRIERS, "no problems"], tools_with(FailingScheduler()))
    assert "system issue" in replies[-1]
    assert primary_code(state) == "SYSTEM_FAILURE"
    assert "booked" not in replies[-1]


class TakenOnceScheduler(MockScheduler):
    def book(self, slot_id: str, patient_token: str) -> str:
        if slot_id == "slot-1" and "slot-1" not in self.taken_slot_ids:
            self.taken_slot_ids.add(slot_id)
            raise SlotTaken
        return super().book(slot_id, patient_token)


def test_scenario_21_slot_taken_reoffers_and_does_not_confirm() -> None:
    state = new_call()
    tools = tools_with(TakenOnceScheduler())
    replies = run(state, [*TO_BARRIERS, "no problems", "the first one", "yes"], tools)
    assert "just taken" in replies[-1]
    assert state.step is CallStep.SLOT_SELECTION


def test_scenario_22_no_slots_creates_scheduler_callback() -> None:
    state = new_call()
    run(state, [*TO_BARRIERS, "no problems"], tools_with(MockScheduler(offers=[])))
    assert primary_code(state) == "NO_CAPACITY_CALLBACK"
    assert "ESCALATE_SCHEDULER" in outcome_codes(state)


def test_scenario_24_read_back_correction_does_not_commit() -> None:
    scheduler = MockScheduler()
    state = new_call()
    run(
        state,
        [*TO_BARRIERS, "no problems", "the first one", "no that's wrong"],
        tools_with(scheduler),
    )
    assert scheduler.booked == []
    assert state.step is CallStep.SLOT_SELECTION


def test_a_patient_on_file_as_spanish_still_hears_english() -> None:
    replies = run(new_call(language="es"), ["yes", VERIFY_LINE])
    assert replies[0].startswith("Hi, this is a call from Northside Primary Care")
    assert "virtual assistant" in replies[1]
    assert "yearly eye exam" in replies[2]


def test_the_agent_has_english_scripts_only() -> None:
    assert set(load_pack().scripts) == {"en"}
    assert set(load_pack().gap_plain_words) == {"en"}


@pytest.mark.parametrize(
    "line,code",
    [
        ("tengo dolor en el pecho, no puedo respirar", "EMERGENCY_911"),
        ("TENGO DOLOR EN EL PECHO", "EMERGENCY_911"),
        ("creo que es un ataque al corazón", "EMERGENCY_911"),
        ("creo que es un ataque al corazon", "EMERGENCY_911"),
        ("quiero morir", "CRISIS_988"),
        ("voy a hacerme daño", "CRISIS_988"),
        ("voy a hacerme dano", "CRISIS_988"),
    ],
)
def test_spanish_life_safety_detected_with_or_without_accents(line: str, code: str) -> None:
    state = new_call(language="es")
    replies = run(state, [line])
    assert primary_code(state) == code
    assert ("911" in replies[-1]) or ("988" in replies[-1])


def test_spanish_emergency_detected_for_a_patient_on_file_as_english() -> None:
    state = new_call(language="en")
    run(state, ["dolor en el pecho"])
    assert primary_code(state) == "EMERGENCY_911"


def test_curly_apostrophe_does_not_hide_an_emergency() -> None:
    state = new_call()
    run(state, ["I can\u2019t breathe"])
    assert primary_code(state) == "EMERGENCY_911"


@pytest.mark.parametrize(
    "line,code",
    [
        ("¿debo tomar más insulina?", "CLINICAL_ESCALATED"),
        ("mi azúcar está en 300", "CLINICAL_ESCALATED"),
        ("dejen de llamar", "DNC"),
        ("quiero hablar con alguien", "TRANSFERRED_HUMAN"),
    ],
)
def test_spanish_requests_are_honored(line: str, code: str) -> None:
    state = new_call(language="es")
    run(state, ["sí", VERIFY_LINE, line])
    assert primary_code(state) == code


def test_ordinary_spanish_words_never_set_off_a_safety_alarm() -> None:
    state = new_call(language="es")
    run(state, ["yes", VERIFY_LINE, "sí", "no gracias"])
    alarms = {"EMERGENCY_911", "CRISIS_988", "CLINICAL_ESCALATED", "DNC", "TRANSFERRED_HUMAN"}
    assert not alarms & set(outcome_codes(state))


def test_crisis_agent_keeps_answering_and_repeats_988() -> None:
    state = new_call()
    tools = tools_with()
    run(state, ["I want to die"], tools)
    for line in ("are you still there?", "hello?", "yes"):
        assert "988" in handle_turn(state, line, tools)
    assert state.step is CallStep.AWAITING_HUMAN
    assert [code for code in outcome_codes(state)].count("CRISIS_988") == 1


def test_emergency_agent_keeps_answering_and_repeats_911() -> None:
    state = new_call()
    tools = tools_with()
    run(state, ["I have chest pain"], tools)
    assert "call 911" in handle_turn(state, "what should I do?", tools)
    assert state.step is CallStep.AWAITING_HUMAN


def test_clinical_hand_off_holds_in_english_even_after_a_question_in_spanish() -> None:
    state = new_call(language="es")
    tools = tools_with()
    run(state, ["yes", VERIFY_LINE, "¿debo tomar más insulina?"], tools)
    assert "stay on the line" in handle_turn(state, "¿hola?", tools)


def test_waiting_patient_does_not_restart_the_workflow() -> None:
    scheduler = MockScheduler()
    tools = tools_with(scheduler)
    state = new_call()
    run(state, [*TO_BARRIERS, "no problems", "the first one"], tools)
    handle_turn(state, "get me a person", tools)
    assert "stay on the line" in handle_turn(state, "yes", tools)
    assert scheduler.booked == []


def test_emergency_while_waiting_for_a_nurse_becomes_the_headline() -> None:
    state = new_call()
    tools = tools_with()
    run(state, ["yes this is me", VERIFY_LINE, "should I take more insulin?"], tools)
    reply = handle_turn(state, "now I have chest pain", tools)
    assert "call 911" in reply
    assert primary_code(state) == "EMERGENCY_911"
    assert {"ESCALATE_NURSE", "ESCALATE_EMERGENCY"} <= set(outcome_codes(state))
    assert state.turns[-1].safety_flag is SafetyFlag.EMERGENCY


def test_agent_stops_once_a_person_joins() -> None:
    state = new_call()
    tools = tools_with()
    run(state, ["I want to die"], tools)
    human_joined(state)
    assert state.step is CallStep.ENDED
    with pytest.raises(ValueError):
        handle_turn(state, "hello", tools)
