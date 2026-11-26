"""The Patient call page: talk to the voice agent turn by turn, then save the call for real."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.outreach.models import Appointment, Conversation, OutreachAttempt
from tests.conftest import API, add_slot

Headers = dict[str, str]
# Patients from add_patient: born 1960-05-17, ZIP 10001.
IDENTITY = ["yes this is me", "1960-05-17 and 10001"]
TO_SLOTS = [*IDENTITY, "yes", "no", "yes", "no problems"]


def preview(client: TestClient, headers: Headers, running: dict[str, object], lines: list[str]):  # noqa: ANN201
    body = {
        "campaign_id": running["campaign_id"],
        "patient_id": running["patient"].patient_id,
        "lines": lines,
    }
    return client.post(f"{API}/patient-call/preview", json=body, headers=headers)


def count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_lists_the_campaigns_callable_patients(
    client: TestClient, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    people = client.get(
        f"{API}/patient-call/patients",
        params={"campaign_id": running["campaign_id"]},
        headers=coordinator_headers,
    ).json()
    assert [person["patient_id"] for person in people] == [running["patient"].patient_id]


def test_the_agent_speaks_first_and_answers_each_line_without_saving(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    start = preview(client, coordinator_headers, running, []).json()
    assert [turn["speaker"] for turn in start["turns"]] == ["agent"]  # the greeting
    assert start["ended"] is False

    answered = preview(client, coordinator_headers, running, IDENTITY).json()
    assert [turn["speaker"] for turn in answered["turns"]] == [
        "agent",
        "patient",
        "agent",
        "patient",
        "agent",
    ]
    assert answered["verified"] is True
    assert count(db, OutreachAttempt) == 0 and count(db, Conversation) == 0


def test_offered_times_come_as_buttons_that_book_when_the_call_is_saved(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    add_slot(db)
    offered = preview(client, coordinator_headers, running, TO_SLOTS).json()
    assert offered["step"] == "slot_selection"
    [choice] = offered["slot_choices"]
    assert choice["reply"] == "the first one" and "Northside Primary Care" in choice["text"]

    lines = [*TO_SLOTS, choice["reply"], "yes"]
    done = preview(client, coordinator_headers, running, lines).json()
    assert done["ended"] is True and done["outcome_status"] == "appointment_scheduled"
    assert count(db, Appointment) == 0  # still only a preview

    body = {
        "campaign_id": running["campaign_id"],
        "patient_id": running["patient"].patient_id,
        "lines": lines,
    }
    saved = client.post(f"{API}/patient-call/finish", json=body, headers=coordinator_headers)
    assert saved.status_code == 201
    assert saved.json()["outcome_status"] == "appointment_scheduled"
    conversation = db.get(Conversation, saved.json()["conversation_id"])
    assert conversation is not None and conversation.ended_at is not None
    appointment = db.scalars(select(Appointment)).one()
    assert appointment.booked_in_conversation_id == conversation.conversation_id


def test_only_a_running_campaigns_eligible_patient_can_be_called(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    body = {"campaign_id": running["campaign_id"], "patient_id": "MRN-999", "lines": []}
    response = client.post(f"{API}/patient-call/preview", json=body, headers=coordinator_headers)
    assert response.json()["error"] == "not_a_member"


def test_staff_cannot_use_the_patient_call_page(
    client: TestClient, staff_headers: Headers, running: dict[str, object]
) -> None:
    assert preview(client, staff_headers, running, []).status_code == 403
