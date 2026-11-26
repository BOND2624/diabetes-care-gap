"""A whole call: queue, worker, orchestrator and database."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.worker import drain_queue, process_job, run_simulated_conversation
from app.outreach import calls
from app.outreach.batches import queue_batch
from app.outreach.closure import run_nightly_closure
from app.outreach.enums import (
    AppointmentStatus,
    CareGapStatus,
    OutcomeStatus,
    WorkflowStatus,
    WorklistStatus,
)
from app.outreach.job_queue import InMemoryJobQueue, OutreachJob
from app.outreach.models import (
    Appointment,
    CallOutcome,
    ConversationTurn,
    OutreachAttempt,
    WorklistItem,
)
from app.outreach.pack import load_pack
from tests.conftest import (
    API,
    add_gap,
    add_member,
    add_patient,
    add_slot,
    create_campaign_via_api,
    move_campaign_to_running,
)

Headers = dict[str, str]
VERIFIED = ("yes this is me", "{date_of_birth} and {zip_code}")


class FixedDialer:
    def __init__(self, result: str) -> None:
        self.result = result

    def start_call(self, outreach_job_id: str) -> str:
        return self.result


@pytest.fixture
def running(
    client: TestClient, db: Session, coordinator_headers: Headers, admin_headers: Headers
) -> dict[str, object]:
    patient = add_patient(db)
    gap = add_gap(db, patient)
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    member = add_member(db, campaign_id, patient)
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)
    return {"campaign_id": campaign_id, "patient": patient, "gap": gap, "member": member}


def simulate(db: Session, running: dict[str, object], lines: tuple[str, ...]) -> OutreachAttempt:
    member = running["member"]
    attempt = calls.create_attempt(db, None, member.campaign_member_id)
    run_simulated_conversation(
        db, attempt, member, running["patient"], running["gap"], load_pack(), lines
    )
    db.commit()
    return attempt


def test_booked_call_saves_everything(db: Session, running: dict[str, object]) -> None:
    add_slot(db)
    attempt = simulate(
        db,
        running,
        (*VERIFIED, "yes", "no", "yes", "I have no ride to the clinic", "the first one", "yes"),
    )
    assert attempt.outcome_status is OutcomeStatus.APPOINTMENT_SCHEDULED
    codes = set(db.scalars(select(CallOutcome.outcome_code)))
    assert codes == {
        "GAP_APPT_PENDING",
        "APPT_BOOKED",
        "BARRIER_TRANSPORTATION",
        "ESCALATE_CARE_COORDINATOR",
    }
    primary = db.scalars(select(CallOutcome).where(CallOutcome.is_primary)).one()
    assert primary.outcome_code == "APPT_BOOKED"

    assert db.scalars(select(Appointment)).one().status is AppointmentStatus.BOOKED
    assert running["gap"].status is CareGapStatus.APPOINTMENT_PENDING
    assert running["member"].workflow_status is WorkflowStatus.PAUSED
    assert db.scalars(select(WorklistItem)).one().reason == "Care coordinator hand-off"


def test_transcript_never_stores_identifiers(db: Session, running: dict[str, object]) -> None:
    simulate(db, running, (*VERIFIED, "no, not interested"))
    stored = " ".join(turn or "" for turn in db.scalars(select(ConversationTurn.patient_utterance)))
    assert "1960" not in stored
    assert "10001" not in stored


def test_clinical_call_creates_one_open_item(db: Session, running: dict[str, object]) -> None:
    simulate(db, running, (*VERIFIED, "should I take more insulin?"))
    item = db.scalars(select(WorklistItem)).one()
    # The safety flag and the nurse escalation are one event: one item with both reasons.
    assert item.reason == "Medication request; Clinical question for a nurse"
    # Nobody works the worklist in this test, so the system could not give it to anyone.
    assert item.status is WorklistStatus.UNASSIGNED
    assert item.assigned_role == "staff_coordinator"


def test_callback_creates_callback_item(db: Session, running: dict[str, object]) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    assert db.scalars(select(WorklistItem)).one().item_type == "callback"


def test_opt_out_blocks_the_next_batch(db: Session, running: dict[str, object]) -> None:
    simulate(db, running, (*VERIFIED, "stop calling me"))
    queue = InMemoryJobQueue()
    result = queue_batch(db, queue, running["campaign_id"])
    assert result["queued"] == 0


def test_unanswered_call_records_outcome_and_stays_open(
    db: Session, running: dict[str, object]
) -> None:
    job = OutreachJob(running["campaign_id"], running["member"].campaign_member_id, "PT-TOKEN")
    attempt = process_job(db, job, load_pack(), FixedDialer("no_answer"))
    db.commit()
    assert attempt is not None
    assert attempt.outcome_status is OutcomeStatus.UNREACHABLE
    assert db.scalars(select(CallOutcome)).one().outcome_code == "NO_ANSWER"
    assert running["member"].workflow_status is WorkflowStatus.OPEN


def test_queue_message_carries_ids_and_token_only(db: Session, running: dict[str, object]) -> None:
    queue = InMemoryJobQueue()
    queue_batch(db, queue, running["campaign_id"])
    job = queue.receive()
    assert job is not None
    # Ids, the token and whether it is a booked callback: never a name, phone or birth date.
    assert set(vars(job)) == {
        "campaign_id",
        "campaign_member_id",
        "patient_token",
        "booked_callback",
    }


def test_max_attempts_stops_further_calls(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    for _ in range(3):
        calls.create_attempt(db, None, running["member"].campaign_member_id)
    result = queue_batch(db, InMemoryJobQueue(), running["campaign_id"])
    assert result == {"queued": 0, "skipped": {"max_attempts_reached": 1}}


def test_daily_limit_caps_the_batch(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    patients = []
    for _ in range(3):
        patient = add_patient(db)
        add_gap(db, patient, "Eye")
        patients.append(patient.patient_id)
    campaign_id = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Limited",
            "start_date": "2020-01-01",
            "end_date": "2099-12-31",
            "gap_codes": ["Eye"],
            "calling_window_start": "00:00:00",
            "calling_window_end": "23:59:59",
            "daily_call_limit": 1,
            "patient_ids": patients,
        },
        headers=coordinator_headers,
    ).json()["campaign_id"]
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)

    result = queue_batch(db, InMemoryJobQueue(), campaign_id)
    assert result == {"queued": 1, "skipped": {"daily_call_limit_reached": 2}}


def test_draft_campaign_is_not_called(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    result = queue_batch(db, InMemoryJobQueue(), campaign_id)
    assert result == {"queued": 0, "skipped": {"campaign_not_running": 1}}


def test_outside_calling_window_is_not_called(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    admin_headers: Headers,
) -> None:
    patient = add_patient(db)
    add_gap(db, patient, "Eye")
    campaign_id = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Closed window",
            "start_date": "2020-01-01",
            "end_date": "2099-12-31",
            "gap_codes": ["Eye"],
            "calling_window_start": "00:00:00",
            "calling_window_end": "00:00:01",
            "patient_ids": [patient.patient_id],
        },
        headers=coordinator_headers,
    ).json()["campaign_id"]
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)
    result = queue_batch(db, InMemoryJobQueue(), campaign_id)
    assert result == {"queued": 0, "skipped": {"outside_calling_window": 1}}


def test_run_batch_endpoint_drains_queue_in_mock_mode(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    add_slot(db)
    response = client.post(
        f"{API}/campaigns/{running['campaign_id']}/run-batch", headers=coordinator_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["queued"] == 1
    assert response.json()["processed"] == 1

    summary = client.get(
        f"{API}/dashboard/summary",
        params={"campaign_id": running["campaign_id"]},
        headers=coordinator_headers,
    ).json()
    assert summary["calls_made"] == 1


def test_nightly_closure_sends_past_unconfirmed_visit_back_to_a_person(
    db: Session, running: dict[str, object]
) -> None:
    add_slot(db)
    simulate(db, running, (*VERIFIED, "yes", "no", "yes", "no problems", "the first", "yes"))
    appointment = db.scalars(select(Appointment)).one()
    moment = appointment.appointment_start.replace(year=2031)

    first = run_nightly_closure(db, moment)
    second = run_nightly_closure(db, moment)
    assert first["follow_ups_created"] == 1
    assert second["follow_ups_created"] == 0


def test_nightly_closure_closes_member_once_gap_is_closed(
    db: Session, running: dict[str, object]
) -> None:
    running["gap"].status = CareGapStatus.CLOSED
    db.commit()
    assert run_nightly_closure(db)["members_closed"] == 1
    assert running["member"].workflow_status is WorkflowStatus.CLOSED


def test_drain_skips_job_for_unknown_member(db: Session) -> None:
    queue = InMemoryJobQueue()
    queue.publish(OutreachJob("missing", "missing", "PT-TOKEN"))
    assert drain_queue(db, queue, load_pack()) == 0


def test_crisis_call_with_more_lines_saves_with_one_headline_and_one_item(
    db: Session, running: dict[str, object]
) -> None:
    attempt = simulate(db, running, (*VERIFIED, "I want to die", "are you there?", "hello?"))
    assert attempt.outcome_status is OutcomeStatus.ESCALATED
    primary = db.scalars(select(CallOutcome).where(CallOutcome.is_primary)).one()
    assert primary.outcome_code == "CRISIS_988"
    item = db.scalars(select(WorklistItem)).one()
    assert "Safety concern" in item.reason


def test_nurse_wait_upgraded_to_emergency_keeps_both_reasons(
    db: Session, running: dict[str, object]
) -> None:
    simulate(db, running, (*VERIFIED, "should I take more insulin?", "I have chest pain"))
    primary = db.scalars(select(CallOutcome).where(CallOutcome.is_primary)).one()
    assert primary.outcome_code == "EMERGENCY_911"
    # One task for the call; a person sees both concerns and decides what comes first.
    reason = db.scalars(select(WorklistItem)).one().reason
    assert "Clinical question" in reason
    assert "Safety concern" in reason


def test_retry_spacing_blocks_a_call_too_soon(db: Session, running: dict[str, object]) -> None:
    from datetime import timedelta

    from app.core.database import utc_now
    from app.outreach.call_gates import too_soon_to_retry

    member_id = running["member"].campaign_member_id
    attempt = calls.create_attempt(db, None, member_id)
    assert too_soon_to_retry(db, member_id, utc_now())
    assert queue_batch(db, InMemoryJobQueue(), running["campaign_id"])["skipped"] == {
        "retry_spacing": 1
    }
    attempt.dialed_at = utc_now() - timedelta(hours=25)
    db.flush()
    assert not too_soon_to_retry(db, member_id, utc_now())


def test_call_that_ends_before_a_decision_is_saved_as_dropped(
    db: Session, running: dict[str, object]
) -> None:
    # Only one slot exists, so "the second one" is not a valid choice and the lines run out.
    add_slot(db)
    lines = (*VERIFIED, "yes", "no", "yes", "no problems", "the second one")
    attempt = simulate(db, running, lines)
    assert attempt.outcome_status is OutcomeStatus.UNREACHABLE
    primary = db.scalars(select(CallOutcome).where(CallOutcome.is_primary)).one()
    assert primary.outcome_code == "CALL_DROPPED_PENDING"
    assert running["member"].workflow_status is WorkflowStatus.OPEN


def test_second_conversation_for_one_attempt_is_refused(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    attempt = calls.create_attempt(db, None, running["member"].campaign_member_id)
    db.commit()
    body = {"attempt_id": attempt.attempt_id}
    first = client.post(f"{API}/conversations", json=body, headers=coordinator_headers)
    second = client.post(f"{API}/conversations", json=body, headers=coordinator_headers)
    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"] == "conversation_exists"


def test_database_rejects_duplicate_turn_sequence(db: Session, running: dict[str, object]) -> None:
    import pytest as _pytest
    from sqlalchemy.exc import IntegrityError

    from app.outreach.models import ConversationTurn

    attempt = calls.create_attempt(db, None, running["member"].campaign_member_id)
    conversation = calls.open_conversation(db, None, attempt.attempt_id)
    for _ in range(2):
        db.add(ConversationTurn(conversation_id=conversation.conversation_id, sequence_number=1))
    with _pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
