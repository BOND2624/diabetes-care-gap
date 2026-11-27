"""Records what a call found. One call can write several rows; one row is the headline."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp
from app.core.errors import ApiError, not_found
from app.core.redaction import redact
from app.outreach.enums import OutcomeCategory, WorkflowStatus
from app.outreach.models import (
    CallOutcome,
    CallOutcomeCode,
    CampaignMember,
    OutreachAttempt,
    Patient,
)
from app.outreach.outcome_catalog import SELF_REPORT_OUTCOME_CODE, SUPPRESSING_OUTCOME_CODE
from app.outreach.worklist import create_escalation_once, create_verification_once


@dataclass(frozen=True)
class NewOutcome:
    outcome_code: str
    care_gap_id: str | None = None
    stated_summary: str | None = None
    next_action: str | None = None
    is_primary: bool = False


def _get_active_code(db: Session, outcome_code: str) -> CallOutcomeCode:
    code = db.get(CallOutcomeCode, outcome_code)
    if code is None or not code.is_active:
        raise ApiError(422, "unknown_outcome_code", f"{outcome_code} is not an active code")
    return code


def _validate(outcome: NewOutcome, code: CallOutcomeCode) -> None:
    needs_gap = code.category in (OutcomeCategory.CARE_GAP, OutcomeCategory.BARRIER)
    if needs_gap and outcome.care_gap_id is None:
        raise ApiError(422, "care_gap_required", f"{code.outcome_code} needs care_gap_id")
    if code.category is OutcomeCategory.BARRIER and not outcome.stated_summary:
        raise ApiError(422, "summary_required", f"{code.outcome_code} needs stated_summary")


def _clear_primary(db: Session, attempt_id: str) -> None:
    db.execute(
        update(CallOutcome)
        .where(CallOutcome.attempt_id == attempt_id, CallOutcome.is_primary)
        .values(is_primary=False)
    )


def _suppress_patient(db: Session, actor_id: str | None, campaign_member_id: str) -> None:
    """"Stop calling me": the patient is closed in every campaign they are in, so no campaign
    calls or chats with them again."""
    member = db.get(CampaignMember, campaign_member_id)
    patient = db.get(Patient, member.patient_id) if member else None
    if patient is None:
        return
    memberships = db.scalars(
        select(CampaignMember).where(
            CampaignMember.patient_id == patient.patient_id,
            CampaignMember.workflow_status != WorkflowStatus.CLOSED,
        )
    )
    for row in memberships:
        row.workflow_status = WorkflowStatus.CLOSED
        stamp(row, actor_id)
    log_audit(db, actor_id, "patient.suppress", "patient", patient.patient_id)


def record_outcomes(
    db: Session,
    actor_id: str | None,
    attempt_id: str,
    outcomes: list[NewOutcome],
    conversation_id: str | None = None,
) -> list[CallOutcome]:
    attempt = db.get(OutreachAttempt, attempt_id)
    if attempt is None:
        raise not_found("Outreach attempt")
    if sum(outcome.is_primary for outcome in outcomes) > 1:
        raise ApiError(422, "multiple_primary", "Only one outcome can be the headline")

    saved = []
    for outcome in outcomes:
        code = _get_active_code(db, outcome.outcome_code)
        _validate(outcome, code)
        if outcome.is_primary:
            _clear_primary(db, attempt_id)
        row = CallOutcome(
            attempt_id=attempt_id,
            conversation_id=conversation_id,
            care_gap_id=outcome.care_gap_id,
            outcome_code=outcome.outcome_code,
            stated_summary=redact(outcome.stated_summary) if outcome.stated_summary else None,
            next_action=outcome.next_action,
            is_primary=outcome.is_primary,
        )
        stamp(row, actor_id)
        db.add(row)
        saved.append(row)
        db.flush()
        if code.category is OutcomeCategory.ESCALATION:
            create_escalation_once(
                db,
                actor_id,
                attempt.campaign_member_id,
                code.label,
                conversation_id,
            )
        if code.outcome_code == SUPPRESSING_OUTCOME_CODE:
            _suppress_patient(db, actor_id, attempt.campaign_member_id)
        if code.outcome_code == SELF_REPORT_OUTCOME_CODE:
            # "Already done" closes the outreach; a person confirms it from the records.
            create_verification_once(db, actor_id, attempt.campaign_member_id, conversation_id)
    return saved


def update_outcome(
    db: Session,
    actor_id: str,
    outcome_id: str,
    outcome_code: str | None,
    next_action: str | None,
    is_primary: bool | None,
) -> CallOutcome:
    row = db.get(CallOutcome, outcome_id)
    if row is None:
        raise not_found("Call outcome")
    if outcome_code is not None:
        _get_active_code(db, outcome_code)
        row.outcome_code = outcome_code
    if next_action is not None:
        row.next_action = next_action
    if is_primary is False and row.is_primary:
        raise ApiError(409, "primary_required", "Mark another outcome as primary instead")
    if is_primary is True:
        _clear_primary(db, row.attempt_id)
        db.expire(row, ["is_primary"])
    if is_primary is not None:
        row.is_primary = is_primary
    stamp(row, actor_id)
    log_audit(db, actor_id, "call_outcome.update", "call_outcome", outcome_id)
    return row


def outcomes_for_attempt(db: Session, attempt_id: str) -> Sequence[CallOutcome]:
    return db.scalars(select(CallOutcome).where(CallOutcome.attempt_id == attempt_id)).all()
