"""One care gap per campaign: a campaign with two is refused, and a booked visit ends the
outreach for that patient."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.conversation.worker import run_simulated_conversation
from app.outreach import calls
from app.outreach.enums import WorkflowStatus
from app.outreach.pack import load_pack
from tests.conftest import API, add_slot, create_campaign_via_api
from tests.scenarios.test_saved_calls import VERIFIED

Headers = dict[str, str]
TO_BOOKING = (*VERIFIED, "yes", "no", "yes", "no problems", "the first one", "yes")


def test_a_campaign_with_two_care_gaps_is_refused(
    client: TestClient, coordinator_headers: Headers
) -> None:
    response = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Two gaps",
            "start_date": "2099-01-01",
            "end_date": "2099-02-01",
            "gap_codes": ["A1c", "KED"],
        },
        headers=coordinator_headers,
    )
    assert response.status_code == 422
    assert response.json()["error"] == "one_care_gap"


def test_a_draft_cannot_be_edited_to_two_care_gaps(
    client: TestClient, coordinator_headers: Headers
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers, ("Eye",))
    response = client.patch(
        f"{API}/campaigns/{campaign_id}",
        json={"gap_codes": ["Eye", "PCP"]},
        headers=coordinator_headers,
    )
    assert response.status_code == 422
    assert response.json()["error"] == "one_care_gap"


def test_a_single_gap_campaign_pauses_after_booking(
    db: Session, running: dict[str, object]
) -> None:
    add_slot(db)
    member = running["member"]
    attempt = calls.create_attempt(db, None, member.campaign_member_id)
    run_simulated_conversation(
        db, attempt, member, running["patient"], running["gap"], load_pack(), TO_BOOKING
    )
    db.commit()
    assert member.workflow_status is WorkflowStatus.PAUSED
