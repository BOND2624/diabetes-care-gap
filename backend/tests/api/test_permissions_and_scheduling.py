"""Per-user permissions, patient names and MRN details, and campaign slot capacity."""

from datetime import date, time, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.access.permissions import ROLE_DEFAULTS
from app.core.database import utc_now
from app.outreach.enums import AppRole
from app.outreach.models import AppointmentSlot
from tests.conftest import (
    API,
    add_gap,
    add_member,
    add_patient,
    add_user,
    auth_header,
    create_campaign_via_api,
)

Headers = dict[str, str]


def permissions_url(user_id: str) -> str:
    return f"{API}/users/{user_id}/permissions"


def test_new_users_start_with_their_role_defaults(
    client: TestClient, db: Session, admin_headers: Headers
) -> None:
    staff = add_user(db, AppRole.STAFF)
    view = client.get(permissions_url(staff.user_id), headers=admin_headers).json()
    assert set(view["permissions"]) == ROLE_DEFAULTS[AppRole.STAFF]
    assert view["is_custom"] is False and view["editable"] is True
    assert {"view_dashboard", "claim_worklist"} <= set(view["permissions"])
    assert len(view["catalog"]) == 13


def test_a_granted_permission_opens_the_api_and_a_removed_one_closes_it(
    client: TestClient, db: Session, admin_headers: Headers, coordinator_headers: Headers
) -> None:
    staff = add_user(db, AppRole.STAFF)
    staff_headers = auth_header(staff)
    body = {"first_name": "Maria", "last_name": "Dsouza", "phone_number": "+15550001111",
            "date_of_birth": "1962-04-15", "zip_code": "10001"}  # fmt: skip
    assert client.post(f"{API}/patients", json=body, headers=staff_headers).status_code == 403

    chosen = sorted((ROLE_DEFAULTS[AppRole.STAFF] - {"view_conversations"}) | {"add_patients"})
    saved = client.put(
        permissions_url(staff.user_id), json={"permissions": chosen}, headers=admin_headers
    )
    assert saved.json()["is_custom"] is True
    assert client.post(f"{API}/patients", json=body, headers=staff_headers).status_code == 201
    assert client.get(f"{API}/conversations", headers=staff_headers).status_code == 403
    me = client.get(f"{API}/auth/me", headers=staff_headers).json()
    assert "add_patients" in me["permissions"] and "view_conversations" not in me["permissions"]

    reset = client.put(
        permissions_url(staff.user_id), json={"permissions": None}, headers=admin_headers
    )
    assert reset.json()["is_custom"] is False
    assert client.post(f"{API}/patients", json=body, headers=staff_headers).status_code == 403
    actions = set(db.scalars(select(AuditEvent.action_type)))
    assert "user.permissions" in actions


def test_admins_keep_every_permission_and_unknown_keys_are_refused(
    client: TestClient, db: Session, admin_headers: Headers
) -> None:
    other_admin = add_user(db, AppRole.ADMIN)
    locked = client.put(
        permissions_url(other_admin.user_id), json={"permissions": []}, headers=admin_headers
    )
    assert locked.json()["error"] == "admin_has_all"
    staff = add_user(db, AppRole.STAFF)
    unknown = client.put(
        permissions_url(staff.user_id),
        json={"permissions": ["manage_users"]},
        headers=admin_headers,
    )
    assert unknown.json()["error"] == "unknown_permission"


def test_patient_full_name_hospital_and_campaigns(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    patient = add_patient(db, last_name="Dsouza", hospital="Riverside General Hospital")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    add_member(db, campaign_id, patient)
    url = f"{API}/patients/{patient.patient_id}"
    record = client.get(url, headers=coordinator_headers).json()
    assert record["full_name"] == "Alex Dsouza"
    assert record["hospital"] == "Riverside General Hospital"
    campaigns = client.get(f"{url}/campaigns", headers=coordinator_headers).json()
    assert [c["campaign_name"] for c in campaigns] == ["Test campaign"]
    # The patient search is by MRN only: a name finds nobody, the MRN (or part of it) finds them.
    by_name = client.get(f"{API}/patients?search=dsouza", headers=coordinator_headers).json()
    assert by_name["total"] == 0
    for term in (patient.patient_id, patient.patient_id.lower(), patient.patient_id[-3:]):
        found = client.get(f"{API}/patients", params={"search": term}, headers=coordinator_headers)
        assert [row["patient_id"] for row in found.json()["items"]] == [patient.patient_id]


def add_free_slot(db: Session, day: date, hour: int, service: str = "eye_exam") -> None:
    db.add(
        AppointmentSlot(
            appointment_date=day,
            start_time=time(hour, 0),
            end_time=time(hour, 30),
            provider_name="Dr. Chen",
            location="Northside Primary Care, 45 Oak Avenue",
            service=service,
        )
    )
    db.commit()


def test_capacity_counts_free_slots_in_the_campaign_dates_and_adds_more(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    for _ in range(5):
        patient = add_patient(db)
        add_gap(db, patient, "Eye")
        add_member(db, campaign_id, patient)
    tomorrow = utc_now().astimezone().date() + timedelta(days=1)
    for hour in (9, 10, 11):
        add_free_slot(db, tomorrow, hour)

    url = f"{API}/campaigns/{campaign_id}/capacity"
    capacity = client.get(url, headers=coordinator_headers).json()
    assert (capacity["eligible"], capacity["needing_visit"]) == (5, 5)
    assert capacity["available_slots"] == 3
    assert (capacity["schedulable"], capacity["remaining"]) == (3, 2)
    assert len(capacity["schedulable_member_ids"]) == 3

    added = client.post(
        f"{API}/campaigns/{campaign_id}/add-slots",
        json={"service": "eye_exam", "count": 2},
        headers=admin_headers,
    )
    assert added.json() == {"added": 2}
    after = client.get(url, headers=coordinator_headers).json()
    assert (after["schedulable"], after["remaining"]) == (5, 0)

    availability = client.get(
        f"{API}/appointment-slots/availability",
        params={"from_date": tomorrow.isoformat(), "to_date": tomorrow.isoformat()},
        headers=coordinator_headers,
    ).json()
    assert availability["available"] >= 3


def test_worklist_shows_name_hospital_care_gap_and_a_suggested_slot(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    staff_coordinator_headers: Headers,
) -> None:
    patient = add_patient(db, last_name="Lee", hospital="St. Mary's Hospital")
    add_gap(db, patient, "Eye")
    campaign_id = create_campaign_via_api(client, coordinator_headers, ("Eye",))
    member = add_member(db, campaign_id, patient)
    add_free_slot(db, utc_now().date() + timedelta(days=2), 10)
    client.post(
        f"{API}/worklist",
        json={
            "campaign_member_id": member.campaign_member_id,
            "item_type": "callback",
            "reason": "Call back later",
        },
        headers=staff_coordinator_headers,
    )
    item = client.get(f"{API}/worklist", headers=staff_coordinator_headers).json()["items"][0]
    assert item["patient_name"] == "Alex Lee"
    assert item["hospital"] == "St. Mary's Hospital"
    assert item["care_gap_code"] == "Eye"
    assert item["suggested_slot_start"].endswith("10:00:00")
    assert "suggested_slot_location" not in item  # no clinic name on screen (one hospital)
