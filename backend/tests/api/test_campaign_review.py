"""Send back, resubmit, and schedule validation on create and edit."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from tests.conftest import API, add_gap, add_member, add_patient, create_campaign_via_api

Headers = dict[str, str]


def test_admin_sends_back_with_reason_then_coordinator_resubmits(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    # The patient has the campaign's care gap, so editing (which rebuilds the list) keeps them.
    patient = add_patient(db)
    add_gap(db, patient, "Eye")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    add_member(db, campaign_id, patient)
    client.post(f"{API}/campaigns/{campaign_id}/submit", headers=coordinator_headers)

    sent_back = client.post(
        f"{API}/campaigns/{campaign_id}/send-back",
        json={"reason": "Narrow the calling window"},
        headers=admin_headers,
    )
    assert sent_back.status_code == 200
    assert sent_back.json()["status"] == "draft"
    assert sent_back.json()["send_back_reason"] == "Narrow the calling window"
    event = db.scalars(
        select(AuditEvent).where(AuditEvent.action_type == "campaign.send_back")
    ).one()
    assert event.change_description == "Narrow the calling window"

    # The draft is editable again, and resubmitting clears the reason.
    edited = client.patch(
        f"{API}/campaigns/{campaign_id}",
        json={"calling_window_start": "09:00:00", "calling_window_end": "17:00:00"},
        headers=coordinator_headers,
    )
    assert edited.status_code == 200
    resubmitted = client.post(f"{API}/campaigns/{campaign_id}/submit", headers=coordinator_headers)
    assert resubmitted.json()["status"] == "submitted"
    assert resubmitted.json()["send_back_reason"] is None


def test_send_back_needs_a_reason_and_a_submitted_campaign(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    draft = client.post(
        f"{API}/campaigns/{campaign_id}/send-back", json={"reason": "x"}, headers=admin_headers
    )
    assert draft.status_code == 409
    add_member(db, campaign_id, add_patient(db))
    assert client.post(
        f"{API}/campaigns/{campaign_id}/submit", headers=coordinator_headers
    ).is_success
    blank = client.post(
        f"{API}/campaigns/{campaign_id}/send-back", json={"reason": "   "}, headers=admin_headers
    )
    assert blank.status_code == 422


def test_campaign_shows_creator_name(client: TestClient, coordinator_headers: Headers) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    campaign = client.get(f"{API}/campaigns/{campaign_id}", headers=coordinator_headers).json()
    assert campaign["created_by_name"] == "campaign_coordinator"


def test_reversed_calling_window_is_rejected_on_create_and_edit(
    client: TestClient, coordinator_headers: Headers
) -> None:
    body = {
        "campaign_name": "Bad window",
        "start_date": "2026-01-01",
        "end_date": "2026-02-01",
        "gap_codes": ["Eye"],
        "calling_window_start": "18:00:00",
        "calling_window_end": "09:00:00",
    }
    created = client.post(f"{API}/campaigns", json=body, headers=coordinator_headers)
    assert created.json()["error"] == "invalid_calling_window"

    campaign_id = create_campaign_via_api(client, coordinator_headers)
    edited = client.patch(
        f"{API}/campaigns/{campaign_id}",
        json={"end_date": "2019-01-01"},
        headers=coordinator_headers,
    )
    assert edited.json()["error"] == "invalid_dates"
