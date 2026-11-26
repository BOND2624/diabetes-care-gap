"""The call-flow gaps that were fixed: failed identity checks, wrong numbers, unclear answers,
and patients with nothing left to call about."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.worker import process_job
from app.core.database import utc_now
from app.outreach.batches import queue_batch
from app.outreach.call_gates import member_block_reason
from app.outreach.enums import CareGapStatus, OutcomeStatus, WorkflowStatus, WorklistItemType
from app.outreach.job_queue import InMemoryJobQueue, OutreachJob
from app.outreach.models import CallOutcome, Campaign, WorklistItem
from app.outreach.pack import load_pack
from tests.scenarios.test_call_flows import VERIFY_LINE, new_call, primary_code, run
from tests.scenarios.test_saved_calls import VERIFIED, FixedDialer, simulate

WRONG_IDENTITY = "01/01/1900 and 00000"


# 1. A failed identity check locks the patient for 24 hours, then calls resume.


def test_a_failed_identity_check_is_retried_after_24_hours_not_dropped(
    db: Session, running: dict[str, object]
) -> None:
    member = running["member"]
    attempt = simulate(db, running, ("yes this is me", *[WRONG_IDENTITY] * 3))
    assert attempt.outcome_status is OutcomeStatus.VERIFICATION_FAILED
    assert member.workflow_status is WorkflowStatus.OPEN  # still in the calling list

    campaign = db.get(Campaign, running["campaign_id"])
    now = utc_now()
    assert member_block_reason(db, campaign, member, now) == "verification_lock"
    assert member_block_reason(db, campaign, member, now + timedelta(hours=23)) is not None
    assert member_block_reason(db, campaign, member, now + timedelta(hours=25)) is None


def test_the_lock_holds_even_when_retry_spacing_is_shorter(
    db: Session, running: dict[str, object]
) -> None:
    from app.access.system_settings import put_settings
    from app.outreach.enums import AppRole
    from tests.conftest import add_user

    admin = add_user(db, AppRole.ADMIN)
    put_settings(db, admin.user_id, {"retry_spacing_hours": "2"})
    simulate(db, running, ("yes this is me", *[WRONG_IDENTITY] * 3))
    campaign = db.get(Campaign, running["campaign_id"])
    later = utc_now() + timedelta(hours=3)
    assert member_block_reason(db, campaign, running["member"], later) == "verification_lock"


# 2. A wrong number goes to a person and is not dialed again.


def test_a_wrong_number_on_the_call_pauses_and_asks_a_person_to_confirm_it(
    db: Session, running: dict[str, object]
) -> None:
    simulate(db, running, ("wrong number, no one by that name here",))
    assert running["member"].workflow_status is WorkflowStatus.PAUSED
    item = db.scalars(select(WorklistItem)).one()
    assert (item.item_type, item.reason) == (WorklistItemType.ESCALATION, "Data correction")
    result = queue_batch(db, InMemoryJobQueue(), running["campaign_id"])
    assert result == {"queued": 0, "skipped": {"workflow_not_open": 1}}


def test_a_wrong_number_from_the_phone_network_is_handled_the_same_way(
    db: Session, running: dict[str, object]
) -> None:
    job = OutreachJob(running["campaign_id"], running["member"].campaign_member_id, "token")
    attempt = process_job(db, job, load_pack(), FixedDialer("wrong_number"))
    db.commit()
    assert attempt is not None
    codes = set(db.scalars(select(CallOutcome.outcome_code)))
    assert codes == {"WRONG_NUMBER", "ESCALATE_DATA_CORRECTION"}
    assert running["member"].workflow_status is WorkflowStatus.PAUSED
    assert db.scalars(select(WorklistItem)).one().reason == "Data correction"


def test_no_answer_still_goes_back_to_the_retry_queue(
    db: Session, running: dict[str, object]
) -> None:
    job = OutreachJob(running["campaign_id"], running["member"].campaign_member_id, "token")
    process_job(db, job, load_pack(), FixedDialer("no_answer"))
    db.commit()
    assert running["member"].workflow_status is WorkflowStatus.OPEN
    assert db.scalars(select(WorklistItem)).all() == []


# 3. Only a clear yes goes on to the questions.


def test_an_unclear_answer_is_asked_again_and_a_yes_then_continues() -> None:
    state = new_call()
    replies = run(state, ["yes this is me", VERIFY_LINE, "hmm what", "yes"])
    assert "Sorry, I didn't catch that" in replies[3]
    assert "already had this done" in replies[4]  # the first question, only after the yes


def test_two_unclear_answers_end_the_call_with_a_callback_from_a_person() -> None:
    state = new_call()
    replies = run(state, ["yes this is me", VERIFY_LINE, "hmm what", "who knows"])
    assert "A team member will call you back" in replies[-1]
    assert state.outcome_status is OutcomeStatus.CALLBACK_REQUESTED
    assert primary_code(state) == "HUMAN_CALLBACK_SCHEDULED"


def test_the_retry_is_said_in_english_whatever_language_is_on_file() -> None:
    state = new_call("es")
    replies = run(state, ["yes this is me", VERIFY_LINE, "eh"])
    assert replies[-1].startswith("Sorry, I didn't catch that")


def test_two_unclear_answers_put_a_callback_on_the_worklist(
    db: Session, running: dict[str, object]
) -> None:
    simulate(db, running, (*VERIFIED, "hmm what", "who knows"))
    item = db.scalars(select(WorklistItem)).one()
    assert item.item_type is WorklistItemType.CALLBACK
    assert "unclear" in item.reason


# 4. Nothing left to call about: skipped, and the batch says why.


def test_a_patient_whose_gap_is_already_booked_is_skipped_with_a_reason(
    db: Session, running: dict[str, object]
) -> None:
    running["gap"].status = CareGapStatus.APPOINTMENT_PENDING  # booked through another campaign
    db.commit()
    result = queue_batch(db, InMemoryJobQueue(), running["campaign_id"])
    assert result == {"queued": 0, "skipped": {"no_open_care_gap": 1}}
