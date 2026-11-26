"""Resolving a worklist item can put a paused patient back into the daily calls."""

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.core.database import utc_now
from app.outreach.batches import queue_batch
from app.outreach.enums import WorkflowStatus
from app.outreach.job_queue import InMemoryJobQueue
from app.outreach.models import OutreachAttempt, WorklistItem
from tests.scenarios.test_saved_calls import VERIFIED, simulate

Headers = dict[str, str]


def coordinator_resolves(
    client: TestClient, headers: Headers, item_id: str, resume: bool
) -> object:
    """A Staff Coordinator may resolve any item, assigned or not."""
    return client.post(
        f"{API}/worklist/{item_id}/resolve",
        json={"resolution_notes": "Called, no answer", "resume_calls": resume},
        headers=headers,
    )


API = "/api/v1"


def only_item(db: Session) -> WorklistItem:
    return db.scalars(select(WorklistItem)).one()


def test_resolving_a_callback_with_call_again_resumes_the_calls(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    member = running["member"]
    assert member.workflow_status is WorkflowStatus.PAUSED

    response = coordinator_resolves(
        client, staff_coordinator_headers, only_item(db).worklist_item_id, True
    )
    assert response.status_code == 200
    db.expire_all()
    assert member.workflow_status is WorkflowStatus.OPEN
    assert db.scalars(
        select(AuditEvent).where(AuditEvent.action_type == "campaign_member.resume")
    ).one()

    # Back in the calling list (retry spacing still applies to the next day's run).
    for attempt in db.scalars(select(OutreachAttempt)):
        attempt.dialed_at = utc_now() - timedelta(days=2)
    db.commit()
    assert queue_batch(db, InMemoryJobQueue(), running["campaign_id"])["queued"] == 1


def test_resolving_without_call_again_keeps_the_patient_paused(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    coordinator_resolves(client, staff_coordinator_headers, only_item(db).worklist_item_id, False)
    db.expire_all()
    assert running["member"].workflow_status is WorkflowStatus.PAUSED


def test_a_patient_who_said_no_is_never_resumed(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    item = only_item(db)
    running["member"].workflow_status = WorkflowStatus.CLOSED  # e.g. refused on a later call
    db.commit()

    response = coordinator_resolves(client, staff_coordinator_headers, item.worklist_item_id, True)
    assert response.json()["error"] == "cannot_resume"
    db.expire_all()
    assert item.status.value != "resolved"  # nothing was resolved either


def test_calls_do_not_resume_while_another_item_is_open(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    # The patient asked a nurse a medication question: an escalation is open.
    simulate(db, running, (*VERIFIED, "should I take more insulin?"))
    escalation = only_item(db)
    callback = client.post(
        f"{API}/worklist",
        json={
            "campaign_member_id": running["member"].campaign_member_id,
            "item_type": "callback",
            "reason": "Call back",
        },
        headers=staff_coordinator_headers,
    ).json()

    response = coordinator_resolves(
        client, staff_coordinator_headers, callback["worklist_item_id"], True
    )
    assert response.json()["error"] == "other_items_open"
    assert escalation.status.value != "resolved"
