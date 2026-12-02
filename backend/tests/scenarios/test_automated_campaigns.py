"""Automated campaigns: the agent talks to a simulated patient at each planned call.

Never a real model here: the agent is the realtime engine on a FakeRealtimeModel (as in the Chat
tests) and the patient is a scripted stand-in for the chat model that plays them.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation import simulation
from app.conversation.live import service as live
from app.conversation.worker import drain_queue
from app.outreach.batches import queue_batch
from app.outreach.enums import CallResult, CampaignMode, OutcomeStatus
from app.outreach.job_queue import InMemoryJobQueue
from app.outreach.models import Appointment, Campaign, CampaignMember, Conversation, OutreachAttempt
from app.outreach.pack import load_pack
from app.outreach.scenarios import CATALOGUE, Scenario, mix
from tests.conftest import API, add_gap, add_member, add_patient, add_slot
from tests.scenarios.test_chat import ASK_DOB, PURPOSE, VERIFY, use_fake_model
from tests.voice_agent.fakes import Say, Tool

Headers = dict[str, str]


@pytest.fixture(autouse=True)
def clean_live_calls() -> Iterator[None]:
    live._calls.clear()
    live.use_engine_factory(None)
    simulation.use_patient_model(None)
    yield
    live._calls.clear()
    live.use_engine_factory(None)
    simulation.use_patient_model(None)


def automated(db: Session, running: dict[str, object], scenario: Scenario) -> CampaignMember:
    db.get(Campaign, running["campaign_id"]).mode = CampaignMode.AUTOMATED
    member = running["member"]
    member.scenario = scenario.value  # type: ignore[attr-defined]
    db.commit()
    return member  # type: ignore[return-value]


class ScriptedPatient:
    """Stands in for the chat model playing the patient: says its lines in order."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = list(lines)
        self.personas: list[str] = []
        self.heard: list[list[simulation.Line]] = []

    def __call__(self, persona: str, lines: list[simulation.Line]) -> str:
        self.personas.append(persona)
        self.heard.append(list(lines))
        return self.lines.pop(0) if self.lines else simulation.HANG_UP


def test_an_automated_patient_books_a_visit_through_the_real_agent(
    db: Session, running: dict[str, object]
) -> None:
    slot = add_slot(db)  # Thursday 10 January 2030, 10:00
    member = automated(db, running, Scenario.BOOKS)
    use_fake_model([
        ASK_DOB, VERIFY, PURPOSE,
        [Tool("find_appointment_slots")],
        [Say("The next open date is 10 January, with one slot. Does that date work?")],
        [Tool("find_appointment_slots", {"date": "2030-01-10"})],
        [Say("On 10 January I have 10:00 AM. Would you like it?")],
        [Say("You selected 10 January at 10:00 AM. Shall I confirm the booking?")],
        [Tool("book_appointment", {"slot_id": slot.slot_id})],
        [Say("You're booked for Thursday, January 10 at 10:00 AM. Goodbye!"), Tool("end_call")],
    ])
    patient = ScriptedPatient(["Yes", "May 17th 1960", "Sure, book me in", "10 January",
                               "10:00 AM", "Yes, confirm the booking"])
    simulation.use_patient_model(patient)

    attempt = simulation.run_automated_call(db, member, running["patient"])  # type: ignore[arg-type]
    db.commit()

    assert attempt is not None
    conversation = db.scalars(
        select(Conversation).where(Conversation.attempt_id == attempt.attempt_id)
    ).one()
    assert conversation.channel == "automated" and conversation.agent_engine == "realtime"
    assert conversation.outcome_status is OutcomeStatus.APPOINTMENT_SCHEDULED
    [appointment] = db.scalars(select(Appointment)).all()
    assert appointment.slot_id == slot.slot_id
    # The simulated patient knew who it is and what to do, and saw the chat's buttons.
    persona = patient.personas[0]
    assert "Date of birth: May 17, 1960" in persona and "call number 1" in persona
    assert "say yes to booking" in persona
    assert any("[Options: 10 Jan" in line.text for lines in patient.heard for line in lines)


def test_a_patient_who_never_answers_is_not_called_through_the_agent(
    db: Session, running: dict[str, object]
) -> None:
    member = automated(db, running, Scenario.NEVER_ANSWERS)
    simulation.use_patient_model(ScriptedPatient([]))
    attempt = simulation.run_automated_call(db, member, running["patient"])  # type: ignore[arg-type]
    assert attempt is not None and attempt.call_result is CallResult.NO_ANSWER
    assert db.scalars(select(Conversation)).all() == []  # no conversation: nobody picked up


def test_the_no_answer_scenario_misses_only_the_first_call() -> None:
    from app.outreach.scenarios import dial_result

    assert dial_result(Scenario.NO_ANSWER_THEN_BOOKS, 1) is CallResult.NO_ANSWER
    assert dial_result(Scenario.NO_ANSWER_THEN_BOOKS, 2) is CallResult.CONNECTED
    assert dial_result(Scenario.BOOKS, 1) is CallResult.CONNECTED


def test_without_a_chat_model_no_automated_call_is_made(
    db: Session, running: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    member = automated(db, running, Scenario.BOOKS)
    monkeypatch.setattr(simulation, "patient_model", lambda: None)
    assert simulation.run_automated_call(db, member, running["patient"]) is None  # type: ignore[arg-type]
    assert db.scalars(select(OutreachAttempt)).all() == []


def test_the_calling_job_sends_an_automated_campaigns_calls_to_the_simulation(
    db: Session, running: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    automated(db, running, Scenario.NEVER_ANSWERS)
    queue = InMemoryJobQueue()
    queue_batch(db, queue, running["campaign_id"], hourly_cap=False)  # type: ignore[arg-type]
    called = []
    real = simulation.run_automated_call
    monkeypatch.setattr(
        simulation,
        "run_automated_call",
        lambda db, member, patient: called.append(member) or real(db, member, patient),
    )
    assert drain_queue(db, queue, load_pack()) == 1
    member = running["member"]
    assert [m.campaign_member_id for m in called] == [member.campaign_member_id]  # type: ignore[attr-defined]


def test_a_callback_scenario_knows_it_is_being_called_back(running: dict[str, object]) -> None:
    patient = running["patient"]
    first = simulation.build_persona(Scenario.CALLBACK_THEN_BOOKS, patient, "an eye exam", 1)  # type: ignore[arg-type]
    later = simulation.build_persona(Scenario.CALLBACK_THEN_BOOKS, patient, "an eye exam", 2)  # type: ignore[arg-type]
    assert "call number 1" in first and "call number 2" in later
    assert "call you back tomorrow at ten" in first


def test_the_mix_gives_even_a_small_campaign_a_variety_and_follows_the_weights() -> None:
    assert len(set(mix(10))) >= 8
    hundred = mix(100)
    assert hundred.count(Scenario.BOOKS) == 28
    assert {info.scenario for info in CATALOGUE} == set(hundred)
    assert mix(5, start=5) == mix(10)[5:]  # patients added later continue the same mix


def test_an_automated_campaign_gets_its_scenarios_when_it_starts_and_they_can_be_changed(
    client: TestClient,
    db: Session,
    admin_headers: Headers,
    coordinator_headers: Headers,
) -> None:
    patients = []
    for _ in range(6):
        patient = add_patient(db)
        add_gap(db, patient)
        patients.append(patient.patient_id)
    created = client.post(
        f"{API}/campaigns",
        json={"campaign_name": "Simulated", "start_date": "2020-01-01", "end_date": "2099-12-31",
              "gap_codes": ["Eye"], "mode": "automated", "patient_ids": patients},
        headers=coordinator_headers,
    )
    assert created.status_code == 201, created.text
    campaign_id = created.json()["campaign_id"]
    assert created.json()["mode"] == "automated"
    members = client.get(f"{API}/campaigns/{campaign_id}/members", headers=admin_headers).json()
    assert all(m["scenario"] is None for m in members)  # given when the campaign starts

    approved = client.post(
        f"{API}/campaigns/{campaign_id}/approve-and-start", headers=admin_headers
    )
    assert approved.status_code == 200, approved.text
    members = client.get(f"{API}/campaigns/{campaign_id}/members", headers=admin_headers).json()
    assert len({m["scenario"] for m in members}) >= 5

    changed = client.patch(f"{API}/campaign-members/{members[0]['campaign_member_id']}",
                           json={"scenario": "crisis"}, headers=coordinator_headers)
    assert changed.status_code == 200 and changed.json()["scenario"] == "crisis"
    bad = client.patch(f"{API}/campaign-members/{members[0]['campaign_member_id']}",
                       json={"scenario": "nope"}, headers=coordinator_headers)
    assert bad.status_code == 422
    listed = client.get(f"{API}/campaign-scenarios", headers=coordinator_headers).json()
    assert {row["scenario"] for row in listed} == {s.value for s in Scenario}


def test_a_normal_campaigns_patients_have_no_scenario(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    response = client.patch(
        f"{API}/campaign-members/{running['member'].campaign_member_id}",  # type: ignore[attr-defined]
        json={"scenario": "books"},
        headers=coordinator_headers,
    )
    assert response.status_code == 409


def test_patients_added_to_a_running_automated_campaign_get_a_scenario(
    db: Session, running: dict[str, object]
) -> None:
    from app.outreach.scenarios import assign_scenarios

    campaign = db.get(Campaign, running["campaign_id"])
    campaign.mode = CampaignMode.AUTOMATED
    db.commit()
    assert assign_scenarios(db, None, campaign) == 1
    patient = add_patient(db)
    add_gap(db, patient)
    newcomer = add_member(db, running["campaign_id"], patient)
    assert assign_scenarios(db, None, campaign) == 1
    assert newcomer.scenario is not None
