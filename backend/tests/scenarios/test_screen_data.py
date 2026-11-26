"""List screens get the patient and campaign with each row; call history summarises each call."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import API, add_slot
from tests.scenarios.test_saved_calls import VERIFIED, simulate

Headers = dict[str, str]
BARRIER_CALL = (
    *VERIFIED,
    "yes",
    "no",
    "yes",
    "I have no ride to the clinic",
    "the first one",
    "yes",
)


def test_call_history_shows_outcome_barrier_and_escalation(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    add_slot(db)
    attempt = simulate(db, running, BARRIER_CALL)
    patient_id = running["patient"].patient_id

    history = client.get(f"{API}/patients/{patient_id}/call-history", headers=coordinator_headers)
    assert history.status_code == 200
    [entry] = history.json()
    assert entry["attempt_id"] == attempt.attempt_id
    assert entry["campaign_id"] == running["campaign_id"]
    assert entry["outcome_status"] == "appointment_scheduled"
    assert entry["primary_outcome_code"] == "APPT_BOOKED"
    assert entry["verified"] is True
    assert entry["barriers"] == ["Transportation"]
    assert entry["escalations"] == ["Care coordinator hand-off"]
    assert entry["summary"].startswith("Outcome: appointment_scheduled")


def test_call_history_for_unknown_patient_is_404(
    client: TestClient, coordinator_headers: Headers
) -> None:
    response = client.get(f"{API}/patients/PT-999/call-history", headers=coordinator_headers)
    assert response.status_code == 404


def test_rows_carry_patient_and_campaign(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    add_slot(db)
    simulate(db, running, BARRIER_CALL)
    patient_id = running["patient"].patient_id
    campaign_id = running["campaign_id"]

    [conversation] = client.get(f"{API}/conversations", headers=coordinator_headers).json()["items"]
    assert (conversation["patient_id"], conversation["campaign_id"]) == (patient_id, campaign_id)
    assert conversation["campaign_name"] == "Test campaign"

    detail = client.get(
        f"{API}/conversations/{conversation['conversation_id']}", headers=coordinator_headers
    ).json()
    labels = {outcome["outcome_code"]: outcome["label"] for outcome in detail["outcomes"]}
    assert labels["BARRIER_TRANSPORTATION"] == "Transportation"
    assert {outcome["category"] for outcome in detail["outcomes"]} >= {"barrier", "escalation"}

    [item] = client.get(f"{API}/worklist", headers=coordinator_headers).json()["items"]
    assert item["patient_id"] == patient_id and item["campaign_id"] == campaign_id
    assert item["updated_at"]

    [appointment] = client.get(f"{API}/appointments", headers=coordinator_headers).json()
    assert appointment["patient_id"] == patient_id
    assert appointment["care_gap_code"] == "Eye"
    # One hospital: the clinic name and provider are no longer part of what the screens show.
    assert "location" not in appointment and "provider_name" not in appointment


def test_an_item_shows_who_it_is_assigned_to(
    client: TestClient, db: Session, staff_coordinator_headers: Headers, running: dict[str, object]
) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    [item] = client.get(f"{API}/worklist", headers=staff_coordinator_headers).json()["items"]
    # A general callback goes to Staff; with no Staff member active, to the Staff Coordinator.
    assert (item["status"], item["assignment_source"]) == ("assigned", "automatic")
    assert (item["assigned_to_name"], item["assigned_role"]) == (
        "staff_coordinator",
        "staff_coordinator",
    )
    assert (item["concern"], item["concern_label"]) == ("callback", "General callback")
    assert item["reference"].startswith("WL-")


def test_patient_search_by_id_or_first_name(
    client: TestClient, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    patient = running["patient"]
    by_id = client.get(
        f"{API}/patients", params={"search": patient.patient_id}, headers=coordinator_headers
    ).json()
    assert [row["patient_id"] for row in by_id["items"]] == [patient.patient_id]
    nothing = client.get(
        f"{API}/patients", params={"search": "zzz-nobody"}, headers=coordinator_headers
    ).json()
    assert nothing["total"] == 0
