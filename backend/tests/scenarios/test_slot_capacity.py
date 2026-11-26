"""Slots fit a patient only when they are the right kind of visit, inside the campaign's days,
and not needed by another campaign running at the same time.

For now there is one clinic, Northside Primary Care (service primary_care), and it offers every
visit. OTHER_CLINIC stands for a slot at a clinic that does not offer the visit (none is seeded
today): it must never be counted, offered or booked."""

from datetime import date, time, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.adapters.database_scheduler import DatabaseScheduler
from app.core.database import utc_now
from app.outreach.enums import WorkflowStatus, WorklistItemType
from app.outreach.models import Appointment, AppointmentSlot, CampaignMember
from app.outreach.worklist import create_item
from app.reporting.scheduling import worklist_suggestions
from tests.conftest import (
    API,
    add_gap,
    add_member,
    add_patient,
    create_campaign_via_api,
    move_campaign_to_running,
)
from tests.scenarios.test_saved_calls import VERIFIED, simulate

Headers = dict[str, str]
CLINIC = "eye_exam"
OTHER_CLINIC = "other_clinic"
TO_BOOKING = (*VERIFIED, "yes", "no", "yes", "no problems", "the first one", "yes")


def tomorrow() -> date:
    return utc_now().astimezone().date() + timedelta(days=1)


def add_free_slot(db: Session, service: str, day: date | None = None, hour: int = 9) -> str:
    slot = AppointmentSlot(
        appointment_date=day or tomorrow(),
        start_time=time(hour, 0),
        end_time=time(hour, 30),
        provider_name="Dr. Chen" if service == CLINIC else "Dr. Other",
        location="Northside Primary Care, 45 Oak Avenue" if service == CLINIC else "Other Clinic",
        service=service,
    )
    db.add(slot)
    db.commit()
    return slot.slot_id


def campaign_with_patients(
    client: TestClient, db: Session, headers: Headers, count: int, code: str = "Eye"
) -> tuple[str, list[CampaignMember]]:
    campaign_id = create_campaign_via_api(client, headers, (code,))
    members = []
    for _ in range(count):
        patient = add_patient(db)
        add_gap(db, patient, code)
        members.append(add_member(db, campaign_id, patient))
    return campaign_id, members


def capacity(client: TestClient, headers: Headers, campaign_id: str) -> dict[str, object]:
    return client.get(f"{API}/campaigns/{campaign_id}/capacity", headers=headers).json()


def service_row(result: dict[str, object], service: str) -> dict[str, int]:
    return next(row for row in result["services"] if row["service"] == service)


def test_only_slots_of_the_needed_service_count(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    campaign_id, _ = campaign_with_patients(client, db, coordinator_headers, 2, "Eye")
    add_free_slot(db, CLINIC)
    for hour in (9, 10, 11):
        add_free_slot(db, OTHER_CLINIC, hour=hour)

    result = capacity(client, coordinator_headers, campaign_id)
    eye = service_row(result, CLINIC)
    assert (eye["needing"], eye["free_slots"], eye["shortfall"]) == (2, 1, 1)
    assert [row["service"] for row in result["services"]] == [CLINIC]
    assert (result["available_slots"], result["remaining"]) == (1, 1)


def test_booked_finished_and_refused_patients_do_not_need_a_slot(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    staff_coordinator_headers: Headers,
) -> None:
    campaign_id, members = campaign_with_patients(client, db, coordinator_headers, 4)
    first_slot = add_free_slot(db, CLINIC, hour=9)
    add_free_slot(db, CLINIC, hour=10)
    booked, refused, finished, waiting = members
    booked_gap = client.get(
        f"{API}/patients/{booked.patient_id}/care-gaps", headers=coordinator_headers
    ).json()[0]
    response = client.post(
        f"{API}/appointments",
        json={
            "campaign_member_id": booked.campaign_member_id,
            "care_gap_id": booked_gap["care_gap_id"],
            "slot_id": first_slot,
        },
        headers=staff_coordinator_headers,
    )
    assert response.status_code == 201
    refused.workflow_status = WorkflowStatus.CLOSED  # said no: outreach closed
    finished_gap = client.get(
        f"{API}/patients/{finished.patient_id}/care-gaps", headers=coordinator_headers
    ).json()[0]
    client.patch(
        f"{API}/care-gaps/{finished_gap['care_gap_id']}",
        json={"status": "closed"},
        headers=staff_coordinator_headers,
    )
    db.commit()

    result = capacity(client, coordinator_headers, campaign_id)
    assert result["eligible"] == 4
    assert result["needing_visit"] == 1  # only `waiting`
    assert result["schedulable_member_ids"] == [waiting.campaign_member_id]
    # One free slot is left for the one patient still waiting: booking did not open a gap.
    assert result["remaining"] == 0


def test_campaigns_running_at_the_same_time_share_the_slots(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    # Both created before their patients exist: creating a campaign builds its member list from
    # whoever then has the care gap, so each keeps its own two patients here.
    first = create_campaign_via_api(client, coordinator_headers)
    second = create_campaign_via_api(client, coordinator_headers)
    for campaign_id in (first, second):
        for _ in range(2):
            patient = add_patient(db)
            add_gap(db, patient, "Eye")
            add_member(db, campaign_id, patient)
    for hour in (9, 10, 11):
        add_free_slot(db, CLINIC, hour=hour)

    # A draft does not hold slots yet: the first campaign sees all three.
    move_campaign_to_running(client, first, coordinator_headers, admin_headers)
    assert capacity(client, coordinator_headers, first)["remaining"] == 0
    # The draft itself must leave room for the running campaign's two patients.
    eye = service_row(capacity(client, coordinator_headers, second), CLINIC)
    assert (eye["free_slots"], eye["needed_by_other_campaigns"], eye["available"]) == (3, 2, 1)
    assert eye["shortfall"] == 1

    # Once both are approved or running, both are warned: 4 patients, 3 slots.
    client.post(f"{API}/campaigns/{second}/submit", headers=coordinator_headers)
    client.post(f"{API}/campaigns/{second}/approve", headers=admin_headers)
    assert capacity(client, coordinator_headers, first)["remaining"] == 1


def test_a_finished_campaign_never_warns_about_slots(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    campaign_id, _ = campaign_with_patients(client, db, coordinator_headers, 3)
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)
    client.post(f"{API}/campaigns/{campaign_id}/complete", headers=coordinator_headers)

    result = capacity(client, coordinator_headers, campaign_id)
    assert result["can_schedule"] is False
    assert (result["remaining"], result["services"]) == (0, [])
    refused = client.post(
        f"{API}/campaigns/{campaign_id}/add-slots",
        json={"service": CLINIC, "count": 3},
        headers=admin_headers,
    )
    assert refused.status_code == 409


def test_add_slots_opens_slots_of_the_requested_service(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    campaign_id, _ = campaign_with_patients(client, db, coordinator_headers, 3)
    url = f"{API}/campaigns/{campaign_id}/add-slots"
    no_clinic = client.post(url, json={"service": CLINIC, "count": 1}, headers=admin_headers)
    assert no_clinic.json()["error"] == "no_clinics"

    add_free_slot(db, CLINIC)
    added = client.post(url, json={"service": CLINIC, "count": 2}, headers=admin_headers)
    assert added.json() == {"added": 2}
    places = set(db.execute(select(AppointmentSlot.location, AppointmentSlot.provider_name)))
    assert places == {("Northside Primary Care, 45 Oak Avenue", "Dr. Chen")}
    assert capacity(client, coordinator_headers, campaign_id)["remaining"] == 0

    retired = client.post(url, json={"service": "eye_clinic", "count": 1}, headers=admin_headers)
    assert retired.json()["error"] == "unknown_service"
    unknown = client.post(url, json={"service": "dentist", "count": 1}, headers=admin_headers)
    assert unknown.json()["error"] == "unknown_service"


def test_the_new_campaign_preview_counts_only_the_clinic_that_offers_its_care_gaps(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    add_free_slot(db, CLINIC, hour=9)
    for hour in (9, 10, 11):
        add_free_slot(db, OTHER_CLINIC, hour=hour)
    day = tomorrow().isoformat()
    url = f"{API}/appointment-slots/availability"

    def count(**params: object) -> int:
        query = {"from_date": day, "to_date": day, **params}
        return client.get(url, params=query, headers=coordinator_headers).json()["available"]

    add_free_slot(db, "hba1c_lab", hour=9)  # the lab, at the same time as the eye exam
    assert count() == 5  # no care gaps chosen yet: every free slot
    # Each care gap counts only its own slots, never another care gap's or another clinic's.
    assert count(care_gap_codes=["Eye"]) == 1
    assert count(care_gap_codes=["A1c"]) == 1
    assert count(care_gap_codes=["KED"]) == 0
    assert count(care_gap_codes=["Eye", "A1c", "KED", "PCP"]) == 2
    unknown = client.get(
        url,
        params={"from_date": day, "to_date": day, "care_gap_codes": ["XYZ"]},
        headers=coordinator_headers,
    )
    assert unknown.json()["error"] == "unknown_care_gap"


def test_the_new_campaign_preview_sets_aside_what_running_campaigns_need(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    """The form shows the same number the campaign page will: free slots minus what other
    running (or approved) campaigns still need in the same days."""
    running = create_campaign_via_api(client, coordinator_headers)  # an Eye campaign
    for _ in range(2):
        patient = add_patient(db)
        add_gap(db, patient, "Eye")
        add_member(db, running, patient)
    move_campaign_to_running(client, running, coordinator_headers, admin_headers)
    for hour in (9, 10, 11):
        add_free_slot(db, CLINIC, hour=hour)
    day = tomorrow().isoformat()

    preview = client.get(
        f"{API}/appointment-slots/availability",
        params={"from_date": day, "to_date": day, "care_gap_codes": ["Eye"]},
        headers=coordinator_headers,
    ).json()
    assert preview == {"available": 1, "free_slots": 3, "needed_by_other_campaigns": 2}


def test_the_agent_offers_only_the_right_clinic_inside_the_campaign_days(db: Session) -> None:
    fits = add_free_slot(db, CLINIC, tomorrow(), 9)
    add_free_slot(db, OTHER_CLINIC, tomorrow(), 8)  # sooner, but the wrong clinic
    add_free_slot(db, CLINIC, tomorrow() + timedelta(days=10), 9)  # after the campaign
    add_free_slot(db, CLINIC, utc_now().astimezone().date(), 23)  # today: too soon
    scheduler = DatabaseScheduler(
        db, "member", "gap", "conversation", (date(2020, 1, 1), tomorrow() + timedelta(days=2))
    )
    assert [offer.slot_id for offer in scheduler.list_slots("Eye")] == [fits]
    assert scheduler.list_slots("UNKNOWN") == []


def test_a_call_books_the_eye_exam_at_northside_primary_care(
    db: Session, running: dict[str, object]
) -> None:
    add_free_slot(db, OTHER_CLINIC, tomorrow(), 8)
    eye_slot = add_free_slot(db, CLINIC, tomorrow() + timedelta(days=1), 9)
    simulate(db, running, TO_BOOKING)
    appointment = db.scalars(select(Appointment)).one()
    assert appointment.slot_id == eye_slot


def test_worklist_suggests_a_slot_of_the_right_service(
    db: Session, running: dict[str, object]
) -> None:
    add_free_slot(db, OTHER_CLINIC, tomorrow(), 8)
    eye_slot = add_free_slot(db, CLINIC, tomorrow() + timedelta(days=1), 9)
    item = create_item(
        db, None, running["member"].campaign_member_id, WorklistItemType.CALLBACK, "Call back"
    )
    suggestion = worklist_suggestions(db, [item])[item.worklist_item_id]
    assert suggestion.care_gap_code == "Eye"
    assert suggestion.slot is not None and suggestion.slot.slot_id == eye_slot
