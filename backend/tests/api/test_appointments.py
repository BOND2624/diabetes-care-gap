from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.outreach.enums import SlotStatus
from app.outreach.models import AppointmentSlot, PatientCareGap
from tests.conftest import (
    API,
    add_gap,
    add_member,
    add_patient,
    add_slot,
    create_campaign_via_api,
)

Headers = dict[str, str]


@pytest.fixture
def booking(client: TestClient, db: Session, coordinator_headers: Headers) -> dict[str, str]:
    patient = add_patient(db)
    gap = add_gap(db, patient)
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    member = add_member(db, campaign_id, patient)
    return {
        "campaign_member_id": member.campaign_member_id,
        "care_gap_id": gap.care_gap_id,
        "slot_id": add_slot(db).slot_id,
    }


def book(client: TestClient, headers: Headers, body: dict[str, str]) -> object:
    return client.post(f"{API}/appointments", json=body, headers=headers)


def gap_status(db: Session, care_gap_id: str) -> str:
    db.expire_all()
    gap = db.get(PatientCareGap, care_gap_id)
    assert gap is not None
    return gap.status.value


def slot_status(db: Session, slot_id: str) -> SlotStatus:
    db.expire_all()
    slot = db.get(AppointmentSlot, slot_id)
    assert slot is not None
    return slot.slot_status


def test_booking_books_slot_and_updates_gap(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    response = book(client, staff_coordinator_headers, booking)
    assert response.status_code == 201
    assert response.json()["confirmation_id"].startswith("CONF-")
    assert slot_status(db, booking["slot_id"]) is SlotStatus.BOOKED
    assert gap_status(db, booking["care_gap_id"]) == "appointment_pending"


def test_booked_slot_cannot_be_booked_by_another_patient(
    client: TestClient,
    db: Session,
    booking: dict[str, str],
    staff_coordinator_headers: Headers,
    coordinator_headers: Headers,
) -> None:
    book(client, staff_coordinator_headers, booking)
    other = add_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    second = {
        "campaign_member_id": add_member(db, campaign_id, other).campaign_member_id,
        "care_gap_id": add_gap(db, other).care_gap_id,
        "slot_id": booking["slot_id"],
    }
    response = book(client, staff_coordinator_headers, second)
    assert response.status_code == 409
    assert response.json()["error"] == "slot_unavailable"


def test_second_booking_for_same_gap_rejected(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    book(client, staff_coordinator_headers, booking)
    response = book(client, staff_coordinator_headers, booking | {"slot_id": add_slot(db).slot_id})
    assert response.json()["error"] == "duplicate_appointment"


def test_booking_gap_of_another_patient_rejected(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    someone_else = add_gap(db, add_patient(db))
    response = book(
        client, staff_coordinator_headers, booking | {"care_gap_id": someone_else.care_gap_id}
    )
    assert response.json()["error"] == "gap_member_mismatch"


def test_a_visit_cannot_be_booked_at_a_clinic_that_does_not_offer_it(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    # Northside Primary Care offers every visit; a slot of any other kind never takes one.
    other_slot = add_slot(db, service="other_clinic")
    response = book(client, staff_coordinator_headers, booking | {"slot_id": other_slot.slot_id})
    assert response.status_code == 422
    assert response.json()["error"] == "wrong_service"
    assert slot_status(db, other_slot.slot_id) is SlotStatus.AVAILABLE  # nothing was taken
    assert gap_status(db, booking["care_gap_id"]) == "open"


def test_each_care_gap_has_its_own_slots_at_the_same_times_and_no_clinic_name_is_shown(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    """One hospital runs every care gap side by side: at the same date and time there is an
    eye-exam slot and an HbA1c slot, and each care gap sees (and books) only its own."""
    lab_slot = add_slot(db, service="hba1c_lab")  # same date and time as the eye-exam slot
    other_slot = add_slot(db, service="other_clinic")

    def listed(code: str) -> list[dict]:
        return client.get(
            f"{API}/appointment-slots",
            params={"care_gap_code": code},
            headers=staff_coordinator_headers,
        ).json()

    eye, a1c = listed("Eye"), listed("A1c")
    assert {slot["slot_id"] for slot in eye} == {booking["slot_id"]}
    assert {slot["slot_id"] for slot in a1c} == {lab_slot.slot_id}
    assert eye[0]["service_label"] == "Retinal examination"
    assert a1c[0]["service_label"] == "HbA1c test"
    assert (eye[0]["start_time"], eye[0]["appointment_date"]) == (
        a1c[0]["start_time"],
        a1c[0]["appointment_date"],
    )
    assert other_slot.slot_id not in {slot["slot_id"] for slot in eye + a1c}
    assert all("location" not in slot and "provider_name" not in slot for slot in eye + a1c)


def test_two_patients_are_booked_at_the_same_time_for_different_care_gaps(
    client: TestClient,
    db: Session,
    booking: dict[str, str],
    staff_coordinator_headers: Headers,
) -> None:
    from app.outreach.models import CampaignMember

    lab_slot = add_slot(db, service="hba1c_lab")
    lab_patient = add_patient(db)
    lab_gap = add_gap(db, lab_patient, "A1c")
    campaign_id = db.get(CampaignMember, booking["campaign_member_id"]).campaign_id
    member = add_member(db, campaign_id, lab_patient)

    assert book(client, staff_coordinator_headers, booking).status_code == 201  # eye exam
    second = client.post(
        f"{API}/appointments",
        json={
            "campaign_member_id": member.campaign_member_id,
            "care_gap_id": lab_gap.care_gap_id,
            "slot_id": lab_slot.slot_id,
        },
        headers=staff_coordinator_headers,
    )
    assert second.status_code == 201, second.text  # same date and time, another care gap
    # An eye-exam patient can never be put into the lab's slot.
    wrong = client.post(
        f"{API}/appointments",
        json={
            "campaign_member_id": booking["campaign_member_id"],
            "care_gap_id": booking["care_gap_id"],
            "slot_id": add_slot(db, service="hba1c_lab").slot_id,
        },
        headers=staff_coordinator_headers,
    )
    assert wrong.status_code in (409, 422)


def test_appointments_filter_by_care_gap(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    book(client, staff_coordinator_headers, booking)  # an Eye visit
    url = f"{API}/appointments"

    def listed(code: str) -> int:
        params = {"care_gap_code": code}
        return len(client.get(url, params=params, headers=staff_coordinator_headers).json())

    assert (listed("Eye"), listed("A1c")) == (1, 0)
    unknown = client.get(url, params={"care_gap_code": "XYZ"}, headers=staff_coordinator_headers)
    assert unknown.json()["error"] == "unknown_care_gap"


def test_next_dates_list_the_next_two_days_with_free_slots_and_their_counts(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    from datetime import time, timedelta

    from app.core.database import utc_now
    from app.outreach.models import AppointmentSlot

    first = utc_now().astimezone().date() + timedelta(days=1)
    plan = {first: (9, 10, 14), first + timedelta(days=2): (9, 15), first + timedelta(days=3): (9,)}
    for day, hours in plan.items():
        for hour in hours:
            db.add(
                AppointmentSlot(
                    appointment_date=day,
                    start_time=time(hour, 0),
                    end_time=time(hour, 30),
                    provider_name="Dr. Chen",
                    location="Northside Primary Care, 45 Oak Avenue",
                    service="hba1c_lab",
                )
            )
    db.commit()
    found = client.get(
        f"{API}/appointment-slots/next-dates",
        params={"care_gap_code": "A1c"},
        headers=staff_coordinator_headers,
    ).json()
    assert found["dates"] == [
        {"date": first.isoformat(), "available_slot_count": 3},
        {"date": (first + timedelta(days=2)).isoformat(), "available_slot_count": 2},
    ]
    times = client.get(
        f"{API}/appointment-slots",
        params={"care_gap_code": "A1c", "date": first.isoformat(), "status": "available"},
        headers=staff_coordinator_headers,
    ).json()
    assert [slot["start_time"] for slot in times] == ["09:00:00", "10:00:00", "14:00:00"]


def test_the_slot_calendar_reads_one_week_of_one_clinic_with_live_status(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    from datetime import date

    lab_slot = add_slot(db)  # same day and clinic as the booking's slot
    book(client, staff_coordinator_headers, booking)  # the booking's slot is now booked
    week = {"from_date": "2030-01-07", "to_date": "2030-01-13"}

    both = client.get(f"{API}/appointment-slots", params=week, headers=staff_coordinator_headers)
    by_id = {slot["slot_id"]: slot for slot in both.json()}
    assert by_id[booking["slot_id"]]["slot_status"] == "booked"
    assert by_id[lab_slot.slot_id]["slot_status"] == "available"

    clinic = client.get(
        f"{API}/appointment-slots",
        params=week | {"service": "eye_exam"},
        headers=staff_coordinator_headers,
    ).json()
    assert {slot["slot_id"] for slot in clinic} == {booking["slot_id"], lab_slot.slot_id}
    retired = client.get(
        f"{API}/appointment-slots",
        params=week | {"service": "eye_clinic"},
        headers=staff_coordinator_headers,
    )
    assert retired.json()["error"] == "unknown_service"

    next_week = client.get(
        f"{API}/appointment-slots",
        params={"from_date": "2030-01-14", "to_date": "2030-01-20"},
        headers=staff_coordinator_headers,
    ).json()
    assert next_week == []
    assert date(2030, 1, 10).isoformat() == by_id[lab_slot.slot_id]["appointment_date"]

    unknown = client.get(
        f"{API}/appointment-slots", params={"service": "dentist"}, headers=staff_coordinator_headers
    )
    assert unknown.json()["error"] == "unknown_service"


def test_a_booked_slot_says_whose_visit_it_is_and_who_booked_it(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    from app.outreach.models import CampaignMember

    member = db.get(CampaignMember, booking["campaign_member_id"])
    assert member is not None
    appointment = book(client, staff_coordinator_headers, booking).json()

    def calendar_entry() -> dict[str, object]:
        slots = client.get(f"{API}/appointment-slots", headers=staff_coordinator_headers).json()
        return next(slot for slot in slots if slot["slot_id"] == booking["slot_id"])

    entry = calendar_entry()
    assert entry["slot_status"] == "booked"
    assert entry["patient_id"] == member.patient_id
    assert entry["booked_by"] == "staff"  # booked on a screen, not during a call
    assert entry["care_gap_code"] == "Eye"  # which test was booked

    # Cancelling frees the slot: it no longer names anyone.
    client.patch(
        f"{API}/appointments/{appointment['appointment_id']}",
        json={"status": "cancelled"},
        headers=staff_coordinator_headers,
    )
    entry = calendar_entry()
    assert entry["slot_status"] == "available"
    assert entry["patient_id"] is None and entry["booked_by"] is None
    assert entry["care_gap_code"] is None


def test_reserved_slot_cannot_be_reserved_twice(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    url = f"{API}/appointment-slots/{booking['slot_id']}/reserve"
    assert client.post(url, headers=staff_coordinator_headers).status_code == 200
    assert client.post(url, headers=staff_coordinator_headers).status_code == 409


def test_expired_hold_returns_slot_to_pool(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    url = f"{API}/appointment-slots/{booking['slot_id']}/reserve"
    client.post(url, headers=staff_coordinator_headers)
    slot = db.get(AppointmentSlot, booking["slot_id"])
    assert slot is not None
    slot.updated_at = utc_now() - timedelta(minutes=4)
    db.commit()
    assert client.post(url, headers=staff_coordinator_headers).status_code == 200


def test_cancel_releases_slot_and_reopens_gap(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    appointment = book(client, staff_coordinator_headers, booking).json()
    client.patch(
        f"{API}/appointments/{appointment['appointment_id']}",
        json={"status": "cancelled"},
        headers=staff_coordinator_headers,
    )
    assert slot_status(db, booking["slot_id"]) is SlotStatus.AVAILABLE
    assert gap_status(db, booking["care_gap_id"]) == "open"


def _visit_time_passes(db: Session, slot_id: str) -> None:
    slot = db.get(AppointmentSlot, slot_id)
    assert slot is not None
    slot.appointment_date = utc_now().astimezone().date() - timedelta(days=1)
    db.commit()


def test_completed_appointment_closes_gap(
    client: TestClient, db: Session, booking: dict[str, str], staff_coordinator_headers: Headers
) -> None:
    appointment = book(client, staff_coordinator_headers, booking).json()
    _visit_time_passes(db, booking["slot_id"])
    client.patch(
        f"{API}/appointments/{appointment['appointment_id']}",
        json={"status": "completed"},
        headers=staff_coordinator_headers,
    )
    assert gap_status(db, booking["care_gap_id"]) == "closed"


@pytest.mark.parametrize("status", ["completed", "no_show"])
def test_a_future_visit_cannot_be_marked_attended_or_missed(
    client: TestClient,
    db: Session,
    booking: dict[str, str],
    staff_coordinator_headers: Headers,
    status: str,
) -> None:
    appointment = book(client, staff_coordinator_headers, booking).json()
    response = client.patch(
        f"{API}/appointments/{appointment['appointment_id']}",
        json={"status": status},
        headers=staff_coordinator_headers,
    )
    assert response.status_code == 409
    assert response.json()["error"] == "visit_not_yet"
    assert gap_status(db, booking["care_gap_id"]) == "appointment_pending"
    # Cancelling a future visit is still allowed.
    cancelled = client.patch(
        f"{API}/appointments/{appointment['appointment_id']}",
        json={"status": "cancelled"},
        headers=staff_coordinator_headers,
    )
    assert cancelled.status_code == 200


def test_past_slot_cannot_be_reserved_or_booked(
    client: TestClient, db: Session, staff_coordinator_headers: dict[str, str]
) -> None:
    from datetime import date, time, timedelta

    from app.outreach.models import AppointmentSlot

    past = AppointmentSlot(
        appointment_date=date.today() - timedelta(days=2),
        start_time=time(9, 0),
        end_time=time(9, 30),
        provider_name="Dr. Chen",
        location="Northside Primary Care, 45 Oak Avenue",
        service="eye_exam",
    )
    db.add(past)
    db.commit()
    response = client.post(
        f"{API}/appointment-slots/{past.slot_id}/reserve", headers=staff_coordinator_headers
    )
    assert response.status_code == 409
    assert response.json()["error"] == "slot_in_past"

    upcoming = client.get(
        f"{API}/appointment-slots",
        params={"from_date": date.today().isoformat()},
        headers=staff_coordinator_headers,
    ).json()
    assert past.slot_id not in {slot["slot_id"] for slot in upcoming}
