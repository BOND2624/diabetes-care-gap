"""Consumes outreach jobs: re-checks the gates, dials, runs the call and saves the outcome."""

from collections.abc import Callable
from datetime import datetime
from time import perf_counter
from zlib import crc32

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.providers import get_dialer, get_model_client
from app.conversation.adapters.contracts import Dialer
from app.conversation.adapters.database_scheduler import DatabaseScheduler
from app.conversation.nodes.identity import CONFIRM_NUMBER
from app.conversation.orchestrator import handle_turn, human_joined, start_call
from app.conversation.recorder import save_call
from app.conversation.state import CallState, CallStep, PatientContext
from app.conversation.tools import CallTools
from app.core.database import utc_now
from app.outreach import calls
from app.outreach.call_gates import campaign_block_reason, member_block_reason
from app.outreach.campaigns import get_gap_codes
from app.outreach.enums import CallResult, CampaignMode, CareGapStatus, OutcomeStatus
from app.outreach.job_queue import JobQueue, OutreachJob
from app.outreach.models import (
    Campaign,
    CampaignMember,
    OutreachAttempt,
    Patient,
    PatientCareGap,
)
from app.outreach.outcomes import NewOutcome, record_outcomes
from app.outreach.pack import DomainPack

NOT_CONNECTED_CODE = {
    CallResult.NO_ANSWER: "NO_ANSWER",
    CallResult.BUSY: "BUSY",
    CallResult.FAILED: "SYSTEM_FAILURE",
    CallResult.WRONG_NUMBER: "WRONG_NUMBER",
}


def _record_not_connected(db: Session, attempt: OutreachAttempt, result: CallResult) -> None:
    """Rule R1: nothing is said to an unanswered line and no message is left.

    A wrong number goes to a person to confirm instead of back to the retry queue. Outcomes are
    recorded before the status, so the member update sees them.
    """
    if result is CallResult.WRONG_NUMBER:
        outcomes = [
            NewOutcome("WRONG_NUMBER", is_primary=True, next_action=CONFIRM_NUMBER),
            NewOutcome("ESCALATE_DATA_CORRECTION", next_action=CONFIRM_NUMBER),
        ]
    else:
        outcomes = [
            NewOutcome(NOT_CONNECTED_CODE[result], is_primary=True, next_action="Retry queue")
        ]
    record_outcomes(db, None, attempt.attempt_id, outcomes)
    calls.update_attempt(db, None, attempt.attempt_id, result, OutcomeStatus.UNREACHABLE)


def _target_gap(db: Session, campaign_id: str, patient_id: str) -> PatientCareGap | None:
    return db.scalar(
        select(PatientCareGap)
        .where(
            PatientCareGap.patient_id == patient_id,
            PatientCareGap.care_gap_code.in_(get_gap_codes(db, campaign_id)),
            PatientCareGap.status == CareGapStatus.OPEN,
        )
        # Most overdue first; the same order the schedule-availability count assumes.
        .order_by(
            PatientCareGap.due_date.is_(None),
            PatientCareGap.due_date,
            PatientCareGap.care_gap_code,
        )
    )


def run_simulated_conversation(
    db: Session,
    attempt: OutreachAttempt,
    member: CampaignMember,
    patient: Patient,
    gap: PatientCareGap,
    pack: DomainPack,
    patient_lines: tuple[str, ...],
) -> CallState:
    campaign = db.get(Campaign, member.campaign_id)
    if campaign is None:
        raise ValueError("The member's campaign does not exist")
    conversation = calls.open_conversation(db, None, attempt.attempt_id)
    context = PatientContext(
        patient_token=patient.patient_id,
        first_name=patient.first_name,
        date_of_birth=patient.date_of_birth,
        zip_code=patient.zip_code,
        language=patient.preferred_language,
        care_gap_code=gap.care_gap_code,
        care_gap_id=gap.care_gap_id,
    )
    state = CallState(patient=context)
    scheduler = DatabaseScheduler(
        db,
        member.campaign_member_id,
        gap.care_gap_id,
        conversation.conversation_id,
        (campaign.start_date, campaign.end_date),
    )
    tools = CallTools(model=get_model_client(), scheduler=scheduler, pack=pack)

    start_call(state, tools)
    for line in patient_lines:
        if state.step is CallStep.ENDED:
            break
        spoken = line.format(
            date_of_birth=patient.date_of_birth.isoformat(), zip_code=patient.zip_code
        )
        started = perf_counter()
        handle_turn(state, spoken, tools)
        state.turn_latencies_ms.append((perf_counter() - started) * 1000)
    if state.step is CallStep.AWAITING_HUMAN:
        human_joined(state)
    elif state.step is not CallStep.ENDED:
        # The line went quiet before a decision: keep the member open for the retry queue
        # instead of failing the save (which would roll back the whole batch).
        state.end_call(OutcomeStatus.UNREACHABLE, "CALL_DROPPED_PENDING", "Retry queue")
    save_call(db, attempt, conversation, state, tools.model.usage)
    return state


ScriptChooser = Callable[[str, int], int]  # (attempt_id, script count) -> script index


def process_job(
    db: Session,
    job: OutreachJob,
    pack: DomainPack,
    dialer: Dialer | None = None,
    choose_script: ScriptChooser | None = None,
    moment: datetime | None = None,
) -> OutreachAttempt | None:
    """`moment` is the time the rules are judged at: now, unless a simulation says otherwise."""
    campaign = db.get(Campaign, job.campaign_id)
    member = db.get(CampaignMember, job.campaign_member_id)
    if campaign is None or member is None:
        return None
    # Time has passed since queueing, so the rules are checked again just before dialing.
    moment = moment or utc_now()
    if campaign_block_reason(campaign, moment) is not None:
        return None
    if member_block_reason(db, campaign, member, moment, job.booked_callback) is not None:
        return None

    patient = db.get(Patient, member.patient_id)
    gap = _target_gap(db, campaign.campaign_id, member.patient_id)
    if patient is None or gap is None:
        return None

    if campaign.mode is CampaignMode.AUTOMATED:
        # The agent talks to a simulated patient instead of dialing (app.conversation.simulation).
        from app.conversation.simulation import run_automated_call

        return run_automated_call(db, member, patient)

    attempt = calls.create_attempt(db, None, member.campaign_member_id)
    result = CallResult((dialer or get_dialer()).start_call(attempt.attempt_id))
    if result is not CallResult.CONNECTED:
        _record_not_connected(db, attempt, result)
        return attempt

    index = (choose_script or _script_index)(attempt.attempt_id, len(pack.simulated_calls))
    lines = pack.simulated_calls[index]
    run_simulated_conversation(db, attempt, member, patient, gap, pack, lines)
    return attempt


def _script_index(attempt_id: str, script_count: int) -> int:
    return crc32(attempt_id.encode()) % script_count


def drain_queue(
    db: Session,
    queue: JobQueue,
    pack: DomainPack,
    dialer: Dialer | None = None,
    choose_script: ScriptChooser | None = None,
    moment: datetime | None = None,
) -> int:
    """Makes every queued call, one after another."""
    processed = 0
    while (job := queue.receive()) is not None:
        if process_job(db, job, pack, dialer, choose_script, moment) is not None:
            processed += 1
    return processed
