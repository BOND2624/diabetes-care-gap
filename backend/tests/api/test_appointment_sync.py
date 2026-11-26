"""Slot, appointment and agent-calendar state stay in step after booking and cancelling."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.outreach import worklist
from app.outreach.appointments import CALLBACK_NOT_NEEDED
from app.outreach.enums import SlotStatus, WorklistItemType, WorklistStatus
from app.outreach.models import Appointment, AppointmentSlot, WorklistItem
from tests.conftest import API, add_gap, add_member, add_patient, add_slot, create_campaign_via_api

Headers = dict[str, str]
CALLBACK_AT = datetime(2030, 1, 7, 10, tzinfo=UTC)


@pytest.fixture
def member_setup(client: TestClient, db: Session, coordinator_headers: Headers) -> dict[str, str]:
    patient = add_patient(db)
    gap = add_gap(db, patient)
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    member = add_member(db, campaign_id, patient)
    return {
        "campaign_member_id": member.campaign_member_id,
        "care_gap_id": gap.care_gap_id,
        "patient_id": patient.patient_id,
    }


def _callback(db: Session, member_id: str, at: datetime | None = CALLBACK_AT) -> str:
    item = worklist.create_item(
        db, None, member_id, WorklistItemType.CALLBACK, "Call me back", callback_at=at
    )
    db.commit()
    return item.worklist_item_id


def _item(db: Session, item_id: str) -> WorklistItem:
    db.expire_all()
    item = db.get(WorklistItem, item_id)
    assert item is not None
    return item


def _book(client: TestClient, headers: Headers, body: dict[str, str]):
    return client.post(f"{API}/appointments", json=body, headers=headers)


def test_the_slot_shows_booked_then_free_again_in_the_calendar(
    client: TestClient,
    db: Session,
    member_setup: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    slot = add_slot(db)
    body = {**member_setup, "slot_id": slot.slot_id}
    body.pop("patient_id")
    booked = _book(client, staff_coordinator_headers, body).json()
    week = {"from_date": "2030-01-07", "to_date": "2030-01-13", "service": "eye_exam"}
    rows = client.get(f"{API}/appointment-slots", params=week, headers=staff_coordinator_headers)
    shown = next(row for row in rows.json() if row["slot_id"] == slot.slot_id)
    assert shown["slot_status"] == "booked"
    assert shown["patient_id"] == member_setup["patient_id"]

    offered = client.get(
        f"{API}/appointment-slots",
        params={"status": "available", "care_gap_code": "Eye"},
        headers=staff_coordinator_headers,
    ).json()
    assert slot.slot_id not in {row["slot_id"] for row in offered}

    client.patch(
        f"{API}/appointments/{booked['appointment_id']}",
        json={"status": "cancelled"},
        headers=staff_coordinator_headers,
    )
    rows = client.get(f"{API}/appointment-slots", params=week, headers=staff_coordinator_headers)
    shown = next(row for row in rows.json() if row["slot_id"] == slot.slot_id)
    assert shown["slot_status"] == "available"
    assert shown["patient_id"] is None


def test_appointment_start_is_stored_and_sent_as_utc(
    client: TestClient,
    db: Session,
    member_setup: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    slot = add_slot(db)
    body = {**member_setup, "slot_id": slot.slot_id}
    body.pop("patient_id")
    booked = _book(client, staff_coordinator_headers, body).json()
    expected = datetime.combine(slot.appointment_date, slot.start_time).astimezone()
    sent = datetime.fromisoformat(booked["appointment_start"])
    assert sent.tzinfo is not None
    assert sent == expected
    db.expire_all()
    row = db.get(Appointment, booked["appointment_id"])
    assert row is not None
    stored = row.appointment_start
    assert stored.replace(tzinfo=stored.tzinfo or UTC) == expected


def test_a_booking_that_closes_the_last_open_gap_frees_the_agents_callback(
    client: TestClient,
    db: Session,
    member_setup: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    item_id = _callback(db, member_setup["campaign_member_id"])
    calendar = client.get(
        f"{API}/agent-calendar",
        params={"week_start": "2030-01-07"},
        headers=staff_coordinator_headers,
    ).json()
    assert sum(len(h["callbacks"]) for d in calendar["days"] for h in d["hours"]) == 1

    body = {**member_setup, "slot_id": add_slot(db).slot_id}
    body.pop("patient_id")
    assert _book(client, staff_coordinator_headers, body).status_code == 201

    item = _item(db, item_id)
    assert item.status is WorklistStatus.RESOLVED
    assert item.resolution_notes == CALLBACK_NOT_NEEDED
    calendar = client.get(
        f"{API}/agent-calendar",
        params={"week_start": "2030-01-07"},
        headers=staff_coordinator_headers,
    ).json()
    assert sum(len(h["callbacks"]) for d in calendar["days"] for h in d["hours"]) == 0


def test_the_callback_stays_while_another_targeted_gap_is_still_open(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    staff_coordinator_headers: Headers,
) -> None:
    patient = add_patient(db)
    first = add_gap(db, patient)
    add_gap(db, patient)  # a second open eye-exam gap: still something to call about
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    member = add_member(db, campaign_id, patient)
    item_id = _callback(db, member.campaign_member_id)
    body = {
        "campaign_member_id": member.campaign_member_id,
        "care_gap_id": first.care_gap_id,
        "slot_id": add_slot(db).slot_id,
    }
    assert _book(client, staff_coordinator_headers, body).status_code == 201
    assert _item(db, item_id).status is not WorklistStatus.RESOLVED


def test_a_callback_without_a_time_is_left_for_a_person(
    client: TestClient,
    db: Session,
    member_setup: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    item_id = _callback(db, member_setup["campaign_member_id"], at=None)
    body = {**member_setup, "slot_id": add_slot(db).slot_id}
    body.pop("patient_id")
    _book(client, staff_coordinator_headers, body)
    assert _item(db, item_id).status is not WorklistStatus.RESOLVED


def test_callback_times_are_sent_with_their_offset(
    client: TestClient,
    db: Session,
    member_setup: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    _callback(db, member_setup["campaign_member_id"])
    calendar = client.get(
        f"{API}/agent-calendar",
        params={"week_start": "2030-01-07"},
        headers=staff_coordinator_headers,
    ).json()
    sent = [
        cb["callback_at"] for d in calendar["days"] for h in d["hours"] for cb in h["callbacks"]
    ]
    assert [datetime.fromisoformat(value) for value in sent] == [CALLBACK_AT]


def test_cancelling_a_visit_whose_slot_is_out_of_step_still_cancels(
    client: TestClient,
    db: Session,
    member_setup: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    slot = add_slot(db)
    body = {**member_setup, "slot_id": slot.slot_id}
    body.pop("patient_id")
    booked = _book(client, staff_coordinator_headers, body).json()
    db.expire_all()
    row = db.get(AppointmentSlot, slot.slot_id)
    assert row is not None
    row.slot_status = SlotStatus.RESERVED  # e.g. changed by hand in the database
    db.commit()
    response = client.patch(
        f"{API}/appointments/{booked['appointment_id']}",
        json={"status": "cancelled"},
        headers=staff_coordinator_headers,
    )
    assert response.status_code == 200
    db.expire_all()
    assert db.get(AppointmentSlot, slot.slot_id).slot_status is SlotStatus.AVAILABLE


def test_the_callback_hour_frees_up_in_the_agent_calendar_when_resolved(
    client: TestClient,
    db: Session,
    member_setup: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    item_id = _callback(db, member_setup["campaign_member_id"])
    client.post(
        f"{API}/worklist/{item_id}/resolve",
        json={"resolution_notes": "Spoke to the patient"},
        headers=staff_coordinator_headers,
    )
    calendar = client.get(
        f"{API}/agent-calendar",
        params={"week_start": "2030-01-07"},
        headers=staff_coordinator_headers,
    ).json()
    monday = calendar["days"][0]["hours"]
    hour = next(h for h in monday if h["hour"] == CALLBACK_AT.astimezone().hour)
    assert hour["callbacks"] == [] and hour["used"] == 0
