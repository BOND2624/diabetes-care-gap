"""Choosing a campaign's patients (one checkbox each) and adding more while slots allow."""

from datetime import time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.outreach.enums import ContactPreference
from app.outreach.models import AppointmentSlot, Campaign, CampaignMember
from tests.conftest import (
    API,
    add_gap,
    add_patient,
    create_campaign_via_api,
    move_campaign_to_running,
)

Headers = dict[str, str]


def eye_patient(db: Session, **overrides: object) -> str:
    patient = add_patient(db, **overrides)
    add_gap(db, patient, "Eye")
    return patient.patient_id


def free_slots(db: Session, count: int) -> None:
    day = utc_now().astimezone().date() + timedelta(days=1)
    for hour in range(8, 8 + count):
        db.add(
            AppointmentSlot(
                appointment_date=day,
                start_time=time(hour, 0),
                end_time=time(hour, 30),
                provider_name="Dr. Chen",
                location="Northside Primary Care, 45 Oak Avenue",
                service="eye_exam",
            )
        )
    db.commit()


def create(client: TestClient, headers: Headers, patient_ids: list[str]) -> object:
    return client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Q4 Eye outreach",
            "start_date": "2020-01-01",
            "end_date": "2099-12-31",
            "gap_codes": ["Eye"],
            "patient_ids": patient_ids,
        },
        headers=headers,
    )


def members(client: TestClient, headers: Headers, campaign_id: str) -> list[tuple[str, str]]:
    rows = client.get(f"{API}/campaigns/{campaign_id}/members", headers=headers).json()
    return sorted((row["patient_id"], row["eligibility_status"]) for row in rows)


def test_a_campaign_cannot_be_created_with_no_patient_selected(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    eye_patient(db)
    response = create(client, coordinator_headers, [])
    assert response.status_code == 422
    assert response.json()["error"] == "no_patients_selected"
    assert response.json()["message"] == (
        "Select at least one eligible patient before creating the campaign."
    )
    assert db.scalar(select(func.count()).select_from(Campaign)) == 0  # nothing saved


def test_only_the_selected_patients_are_called_and_each_is_checked_again(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    chosen = eye_patient(db)
    not_chosen = eye_patient(db)
    no_consent = eye_patient(db, contact_preference=ContactPreference.MAIL)

    response = create(client, coordinator_headers, [chosen, no_consent, "MRN-999"])
    assert response.status_code == 201
    body = response.json()
    assert (body["selected_count"], body["rejected_count"]) == (1, 2)
    assert {(row["patient_id"], row["reason"]) for row in body["rejected"]} == {
        (no_consent, "contact_preference_mail"),
        ("MRN-999", "no_open_care_gap"),
    }
    # The unselected eligible patient is not a member; the excluded one is listed with why.
    listed = members(client, coordinator_headers, body["campaign_id"])
    assert listed == sorted([(chosen, "eligible"), (no_consent, "excluded")])
    assert not_chosen not in {patient_id for patient_id, _ in listed}


def test_selecting_only_patients_who_fail_the_check_saves_nothing(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    no_consent = eye_patient(db, contact_preference=ContactPreference.MAIL)
    response = create(client, coordinator_headers, [no_consent])
    assert response.status_code == 422
    assert response.json()["error"] == "no_patients_selected"
    assert db.scalar(select(func.count()).select_from(Campaign)) == 0


def test_a_patient_already_in_a_running_campaign_cannot_be_selected_again(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    enrolled = eye_patient(db)
    first = create_campaign_via_api(client, coordinator_headers, patient_ids=[enrolled])
    move_campaign_to_running(client, first, coordinator_headers, admin_headers)
    free = eye_patient(db)

    rows = client.get(
        f"{API}/campaign-eligibility", params={"care_gap_code": "Eye"}, headers=coordinator_headers
    ).json()
    by_id = {row["patient_id"]: row for row in rows}
    assert by_id[enrolled]["selectable"] is False
    assert by_id[enrolled]["enrolled_in"] == "Test campaign"
    assert by_id[free]["selectable"] is True

    body = create(client, coordinator_headers, [enrolled, free]).json()
    assert body["selected_count"] == 1
    assert body["rejected"] == [{"patient_id": enrolled, "reason": "already_enrolled"}]


def test_add_patients_is_refused_without_appointment_capacity(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    first = eye_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers, patient_ids=[first])
    waiting = eye_patient(db)
    capacity = client.get(f"{API}/campaigns/{campaign_id}/capacity", headers=coordinator_headers)
    assert capacity.json()["remaining_capacity"] == 0  # no slots at all

    response = client.post(
        f"{API}/campaigns/{campaign_id}/members",
        json={"patient_ids": [waiting]},
        headers=admin_headers,
    )
    assert response.status_code == 409
    assert response.json()["error"] == "no_capacity"
    assert response.json()["message"].startswith("Additional patients cannot be added")


def test_add_patients_rechecks_capacity_and_never_adds_more_than_it_allows(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    first = eye_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers, patient_ids=[first])
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)
    free_slots(db, 3)  # one is needed by the patient already in the campaign: room for 2
    url = f"{API}/campaigns/{campaign_id}"
    capacity = client.get(f"{url}/capacity", headers=coordinator_headers).json()
    assert (capacity["total_slots"], capacity["booked_slots"], capacity["reserved_slots"]) == (
        3,
        0,
        0,
    )
    assert capacity["remaining_capacity"] == 2
    extra = [eye_patient(db) for _ in range(3)]

    candidates = client.get(f"{url}/candidates", headers=coordinator_headers).json()
    addable = {
        row["patient_id"] for row in candidates if row["selectable"] and not row["is_member"]
    }
    assert addable == set(extra)

    # Three chosen, room for two: the first two are added, the third is refused for lack of a slot.
    added = client.post(f"{url}/members", json={"patient_ids": extra}, headers=admin_headers)
    assert added.status_code == 200, added.text
    body = added.json()
    assert (body["added"], body["remaining_capacity"]) == (2, 0)
    assert body["rejected"] == [{"patient_id": extra[2], "reason": "no_free_slot"}]
    eligible = db.scalar(
        select(func.count())
        .select_from(CampaignMember)
        .where(CampaignMember.campaign_id == campaign_id)
    )
    assert eligible == 3


# ------------------------------------------- the list never holds more patients than slots
@pytest.mark.real_slot_limit
def test_creating_with_more_patients_than_slots_takes_the_first_ones_that_fit(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    chosen = [eye_patient(db) for _ in range(5)]
    free_slots(db, 3)
    response = create(client, coordinator_headers, chosen)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["selected_count"], body["rejected_count"]) == (3, 2)
    assert body["rejected"] == [
        {"patient_id": patient_id, "reason": "no_free_slot"} for patient_id in chosen[3:]
    ]
    listed = members(client, coordinator_headers, body["campaign_id"])
    assert listed == sorted((patient_id, "eligible") for patient_id in chosen[:3])


@pytest.mark.real_slot_limit
def test_a_campaign_with_no_free_slot_is_not_created(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    response = create(client, coordinator_headers, [eye_patient(db)])
    assert response.status_code == 409
    assert response.json()["error"] == "no_capacity"
    assert db.scalar(select(func.count()).select_from(Campaign)) == 0  # nothing saved


@pytest.mark.real_slot_limit
def test_editing_a_draft_and_the_admins_change_are_capped_by_the_slots(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    chosen = [eye_patient(db) for _ in range(4)]
    free_slots(db, 2)
    campaign_id = create(client, coordinator_headers, chosen[:1]).json()["campaign_id"]
    url = f"{API}/campaigns/{campaign_id}"

    edited = client.patch(url, json={"patient_ids": chosen}, headers=coordinator_headers).json()
    assert (edited["selected_count"], edited["rejected_count"]) == (2, 2)

    assert client.post(f"{url}/submit", headers=coordinator_headers).status_code == 200
    changed = client.put(
        f"{url}/selection", json={"patient_ids": chosen[::-1]}, headers=admin_headers
    ).json()
    assert changed["selected_count"] == 2
    assert {row["reason"] for row in changed["rejected"]} == {"no_free_slot"}
    listed = members(client, admin_headers, campaign_id)
    assert listed == sorted((patient_id, "eligible") for patient_id in chosen[:1:-1])


def test_a_member_is_not_added_twice(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    member = eye_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers, patient_ids=[member])
    free_slots(db, 4)
    response = client.post(
        f"{API}/campaigns/{campaign_id}/members",
        json={"patient_ids": [member]},
        headers=admin_headers,
    ).json()
    assert response["added"] == 0
    assert response["rejected"] == [{"patient_id": member, "reason": "already_member"}]


def test_a_completed_campaign_takes_no_more_patients(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    first = eye_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers, patient_ids=[first])
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)
    client.post(f"{API}/campaigns/{campaign_id}/complete", headers=coordinator_headers)
    free_slots(db, 5)
    response = client.post(
        f"{API}/campaigns/{campaign_id}/members",
        json={"patient_ids": [eye_patient(db)]},
        headers=admin_headers,
    )
    assert response.status_code == 409


# ------------------------------------------------- only the Admin selects and unselects
def test_only_the_admin_adds_patients_or_removes_them(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    first, second = eye_patient(db), eye_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers, patient_ids=[first])
    free_slots(db, 4)
    url = f"{API}/campaigns/{campaign_id}"
    for path, body in (
        ("/members", {"patient_ids": [second]}),
        ("/members/remove", {"patient_ids": [first]}),
    ):
        refused = client.post(f"{url}{path}", json=body, headers=coordinator_headers)
        assert refused.status_code == 403
    refused = client.put(
        f"{url}/selection", json={"patient_ids": [second]}, headers=coordinator_headers
    )
    assert refused.status_code == 403


def test_the_admin_changes_the_proposed_list_while_reviewing_but_not_the_coordinator(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    proposed, other = eye_patient(db), eye_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers, patient_ids=[proposed])
    url = f"{API}/campaigns/{campaign_id}"
    assert client.post(f"{url}/submit", headers=coordinator_headers).status_code == 200
    # Submitted: the coordinator can no longer change who is called...
    locked = client.patch(url, json={"patient_ids": [other]}, headers=coordinator_headers)
    assert locked.status_code == 409
    # ...the Admin can: untick the proposed patient, tick another.
    changed = client.put(f"{url}/selection", json={"patient_ids": [other]}, headers=admin_headers)
    assert changed.status_code == 200, changed.text
    assert changed.json()["selected_count"] == 1
    members = client.get(f"{url}/members", headers=admin_headers).json()
    assert [m["patient_id"] for m in members if m["eligibility_status"] == "eligible"] == [other]
    # At least one patient stays selected.
    empty = client.put(f"{url}/selection", json={"patient_ids": []}, headers=admin_headers)
    assert empty.json()["error"] == "no_patients_selected"
    from app.access.models import AuditEvent

    audit = db.scalars(
        select(AuditEvent.action_type).where(AuditEvent.resource_id == campaign_id)
    ).all()
    assert "campaign.build_members" in audit


def test_the_admin_removes_a_patient_from_a_running_campaign(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    from app.outreach.enums import WorklistItemType, WorklistStatus
    from app.outreach.models import WorklistItem
    from app.outreach.worklist import create_item

    stays, leaves = eye_patient(db), eye_patient(db)
    campaign_id = create_campaign_via_api(client, coordinator_headers, patient_ids=[stays, leaves])
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)
    url = f"{API}/campaigns/{campaign_id}"
    # Running: the selection is fixed; patients are removed one by one instead.
    fixed = client.put(f"{url}/selection", json={"patient_ids": [stays]}, headers=admin_headers)
    assert fixed.json()["error"] == "members_locked"
    member = db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id, CampaignMember.patient_id == leaves
        )
    )
    callback = create_item(
        db, None, member.campaign_member_id, WorklistItemType.CALLBACK, "Call me Monday"
    )
    db.commit()

    removed = client.post(
        f"{url}/members/remove", json={"patient_ids": [leaves]}, headers=admin_headers
    )
    assert removed.json() == {"removed": 1}
    db.expire_all()
    assert member.eligibility_status.value == "excluded"
    assert member.member_status == "removed_by_admin"
    item = db.get(WorklistItem, callback.worklist_item_id)
    assert item.status is WorklistStatus.RESOLVED  # the agent will not call them back
    # The campaign keeps at least one patient.
    last = client.post(
        f"{url}/members/remove", json={"patient_ids": [stays]}, headers=admin_headers
    )
    assert last.json()["error"] == "last_patient"
    # The removed patient can be selected for another campaign for this care gap again.
    rows = client.get(
        f"{API}/campaign-eligibility", params={"care_gap_code": "Eye"}, headers=coordinator_headers
    ).json()
    assert next(r for r in rows if r["patient_id"] == leaves)["selectable"] is True