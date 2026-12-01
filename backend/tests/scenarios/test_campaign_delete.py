"""The Admin deletes a campaign: it and everything it produced go; patients and slots stay."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.outreach import calls
from app.outreach.enums import CareGapStatus, OutcomeStatus, SlotStatus
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    Campaign,
    CampaignMember,
    Conversation,
    OutreachAttempt,
    Patient,
    PatientCareGap,
)
from tests.conftest import API, add_slot
from tests.scenarios.test_saved_calls import VERIFIED, simulate

Headers = dict[str, str]


def count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_the_admin_deletes_a_campaign_with_its_calls_and_frees_its_booked_slot(
    client: TestClient, db: Session, admin_headers: Headers, running: dict[str, object]
) -> None:
    slot = add_slot(db)
    attempt = simulate(
        db,
        running,
        (*VERIFIED, "yes", "no", "yes", "I have no ride to the clinic", "the first one", "yes"),
    )
    assert attempt.outcome_status is OutcomeStatus.APPOINTMENT_SCHEDULED
    assert count(db, Appointment) == 1

    response = client.delete(f"{API}/campaigns/{running['campaign_id']}", headers=admin_headers)

    assert response.status_code == 200, response.text
    assert response.json()["appointments"] == 1 and response.json()["slots_freed"] == 1
    db.expire_all()
    for model in (Campaign, CampaignMember, OutreachAttempt, Conversation, Appointment):
        assert count(db, model) == 0
    assert db.get(AppointmentSlot, slot.slot_id).slot_status is SlotStatus.AVAILABLE
    gap = db.get(PatientCareGap, running["gap"].care_gap_id)  # type: ignore[attr-defined]
    assert gap.status is CareGapStatus.OPEN  # it was only waiting for the deleted visit
    assert count(db, Patient) >= 1  # the patient stays
    event = db.scalars(select(AuditEvent).where(AuditEvent.action_type == "campaign.delete")).one()
    assert event.resource_id == running["campaign_id"]


def test_only_the_admin_can_delete_a_campaign(
    client: TestClient, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    response = client.delete(
        f"{API}/campaigns/{running['campaign_id']}", headers=coordinator_headers
    )
    assert response.status_code == 403


def test_a_campaign_with_a_call_in_progress_cannot_be_deleted(
    client: TestClient, db: Session, admin_headers: Headers, running: dict[str, object]
) -> None:
    attempt = calls.create_attempt(db, None, running["member"].campaign_member_id)  # type: ignore[attr-defined]
    db.add(Conversation(attempt_id=attempt.attempt_id))
    db.commit()
    response = client.delete(f"{API}/campaigns/{running['campaign_id']}", headers=admin_headers)
    assert response.status_code == 409
    assert count(db, Campaign) == 1


def test_deleting_a_campaign_that_does_not_exist_is_not_found(
    client: TestClient, admin_headers: Headers
) -> None:
    assert client.delete(f"{API}/campaigns/nope", headers=admin_headers).status_code == 404
