"""The Call Schedule: when the agent's calls and callbacks happen, with their type and status."""

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.outreach import calls
from app.outreach.enums import AppRole, WorklistItemType, WorklistStatus
from app.outreach.worklist import create_item
from tests.conftest import API, add_user, auth_header

Headers = dict[str, str]


def schedule(client: TestClient, headers: Headers, **params: object) -> list[dict]:
    response = client.get(f"{API}/call-schedule", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def callback(db: Session, running: dict[str, object], hours_from_now: float) -> str:
    item = create_item(
        db,
        None,
        running["member"].campaign_member_id,  # type: ignore[attr-defined]
        WorklistItemType.CALLBACK,
        "Patient asked for a callback",
    )
    item.callback_at = (utc_now() + timedelta(hours=hours_from_now)).replace(
        minute=0, second=0, microsecond=0
    )
    db.commit()
    return item.worklist_item_id


def test_a_patient_not_yet_called_has_an_initial_outreach_at_the_next_calling_run(
    client: TestClient, staff_coordinator_headers: Headers, running: dict[str, object]
) -> None:
    rows = schedule(client, staff_coordinator_headers)
    [planned] = [row for row in rows if row["patient_id"] == running["patient"].patient_id]
    assert (planned["call_type"], planned["status"]) == ("initial_outreach", "scheduled")
    assert planned["campaign_name"] == "Test campaign"
    from datetime import datetime

    when = datetime.fromisoformat(planned["scheduled_at"].replace("Z", "+00:00")).astimezone()
    assert when > utc_now()
    assert when.minute % 10 == 0 and when.second == 0  # one of the agent's 10-minute slots


def test_a_callback_shows_its_time_type_and_status_and_moves_when_rescheduled(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    item_id = callback(db, running, 26)
    [row] = [r for r in schedule(client, staff_coordinator_headers) if r["worklist_item_id"]]
    assert (row["call_type"], row["status"]) == ("scheduled_callback", "scheduled")
    # The patient's planned outreach is replaced by the callback (not listed twice).
    assert sum(1 for r in schedule(client, staff_coordinator_headers)
               if r["campaign_member_id"] == row["campaign_member_id"]) == 1

    later = (utc_now() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
    moved = client.patch(
        f"{API}/worklist/{item_id}",
        json={"callback_at": later.isoformat()},
        headers=staff_coordinator_headers,
    )
    assert moved.status_code == 200, moved.text
    [row] = [r for r in schedule(client, staff_coordinator_headers) if r["worklist_item_id"]]
    assert row["call_type"] == "rescheduled_call"


def test_a_callback_nobody_made_is_missed_and_one_the_agent_made_is_completed(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    from app.outreach.models import WorklistItem

    missed = callback(db, running, -3)
    today = (utc_now() - timedelta(days=1)).astimezone().date().isoformat()

    def status_of(item_id: str) -> str:
        rows = schedule(client, staff_coordinator_headers, from_date=today)
        return next(r["status"] for r in rows if r["worklist_item_id"] == item_id)

    assert status_of(missed) == "missed"
    item = db.get(WorklistItem, missed)
    item.status = WorklistStatus.RESOLVED
    item.resolution_notes = "The voice agent called back at the booked time."
    db.commit()
    assert status_of(missed) == "completed"
    item.resolution_notes = "Visit booked: the agent's callback is no longer needed"
    db.commit()
    assert status_of(missed) == "cancelled"


def test_a_call_already_placed_is_completed(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    calls.create_attempt(db, None, running["member"].campaign_member_id)  # type: ignore[attr-defined]
    db.commit()
    rows = schedule(client, staff_coordinator_headers)
    placed = [r for r in rows if r["status"] == "completed"]
    assert [(r["call_type"], r["patient_id"]) for r in placed] == [
        ("initial_outreach", running["patient"].patient_id)
    ]


def test_every_role_may_read_the_schedule_and_bad_ranges_are_refused(
    client: TestClient, db: Session, running: dict[str, object]
) -> None:
    staff = auth_header(add_user(db, AppRole.STAFF))
    assert client.get(f"{API}/call-schedule", headers=staff).status_code == 200
    bad = client.get(
        f"{API}/call-schedule",
        params={"from_date": "2026-12-10", "to_date": "2026-12-01"},
        headers=staff,
    )
    assert bad.json()["error"] == "invalid_dates"


def test_planned_calls_take_one_free_slot_each_after_the_agents_callbacks(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    from tests.conftest import add_gap, add_member, add_patient

    for _ in range(3):
        patient = add_patient(db)
        add_gap(db, patient, "Eye")
        add_member(db, running["campaign_id"], patient)
    rows = [r for r in schedule(client, staff_coordinator_headers) if r["status"] == "scheduled"]
    times = [r["scheduled_at"] for r in rows]
    assert len(times) == 4 and len(set(times)) == 4  # four patients, four different slots
