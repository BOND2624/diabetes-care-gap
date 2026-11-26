"""Care-gap types and outcome codes: the lookups behind dropdowns and validation."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp
from app.core.errors import ApiError, not_found
from app.outreach.enums import OutcomeCategory
from app.outreach.models import CallOutcomeCode, CareGapType


def list_care_gap_types(db: Session, include_inactive: bool = False) -> list[CareGapType]:
    query = select(CareGapType).order_by(CareGapType.care_gap_code)
    if not include_inactive:
        query = query.where(CareGapType.is_active)
    return list(db.scalars(query))


def create_care_gap_type(
    db: Session, actor_id: str, code: str, label: str, service: str, services: dict[str, str]
) -> CareGapType:
    """`services` is the pack's list: a new gap must be closable by a service clinics offer."""
    if db.get(CareGapType, code) is not None:
        raise ApiError(409, "already_exists", "This care-gap code already exists")
    if service not in services:
        raise ApiError(422, "unknown_service", f"Choose one of: {', '.join(sorted(services))}")
    gap_type = CareGapType(care_gap_code=code, label=label, service=service)
    stamp(gap_type, actor_id)
    db.add(gap_type)
    log_audit(db, actor_id, "care_gap_type.create", "care_gap_type", code)
    return gap_type


def update_care_gap_type(
    db: Session, actor_id: str, code: str, label: str | None, is_active: bool | None
) -> CareGapType:
    gap_type = db.get(CareGapType, code)
    if gap_type is None:
        raise not_found("Care-gap type")
    if label is not None:
        gap_type.label = label
    if is_active is not None:
        gap_type.is_active = is_active
    stamp(gap_type, actor_id)
    log_audit(db, actor_id, "care_gap_type.update", "care_gap_type", code)
    return gap_type


def list_outcome_codes(
    db: Session, category: OutcomeCategory | None = None, include_inactive: bool = False
) -> list[CallOutcomeCode]:
    query = select(CallOutcomeCode).order_by(CallOutcomeCode.outcome_code)
    if category is not None:
        query = query.where(CallOutcomeCode.category == category)
    if not include_inactive:
        query = query.where(CallOutcomeCode.is_active)
    return list(db.scalars(query))


def create_outcome_code(
    db: Session,
    actor_id: str,
    code: str,
    category: OutcomeCategory,
    label: str,
) -> CallOutcomeCode:
    if db.get(CallOutcomeCode, code) is not None:
        raise ApiError(409, "already_exists", "This outcome code already exists")
    outcome_code = CallOutcomeCode(outcome_code=code, category=category, label=label)
    stamp(outcome_code, actor_id)
    db.add(outcome_code)
    log_audit(db, actor_id, "call_outcome_code.create", "call_outcome_code", code)
    return outcome_code


def update_outcome_code(
    db: Session,
    actor_id: str,
    code: str,
    label: str | None,
    is_active: bool | None,
) -> CallOutcomeCode:
    outcome_code = db.get(CallOutcomeCode, code)
    if outcome_code is None:
        raise not_found("Outcome code")
    if label is not None:
        outcome_code.label = label
    if is_active is not None:
        outcome_code.is_active = is_active
    stamp(outcome_code, actor_id)
    log_audit(db, actor_id, "call_outcome_code.update", "call_outcome_code", code)
    return outcome_code
