from fastapi import APIRouter

from app.api.dependencies import AdminOnly, AnyRole, DbSession
from app.api.schemas.lookups import (
    CareGapTypeCreate,
    CareGapTypeOut,
    CareGapTypeUpdate,
    OutcomeCodeCreate,
    OutcomeCodeOut,
    OutcomeCodeUpdate,
)
from app.outreach import lookups
from app.outreach.enums import OutcomeCategory
from app.outreach.pack import load_pack

router = APIRouter(tags=["lookups"])


@router.get("/care-gap-types")
def list_care_gap_types(
    db: DbSession, _: AnyRole, include_inactive: bool = False
) -> list[CareGapTypeOut]:
    rows = lookups.list_care_gap_types(db, include_inactive)
    return [CareGapTypeOut.model_validate(row) for row in rows]


@router.post("/care-gap-types", status_code=201)
def create_care_gap_type(
    body: CareGapTypeCreate, db: DbSession, admin: AdminOnly
) -> CareGapTypeOut:
    row = lookups.create_care_gap_type(
        db, admin.user_id, body.care_gap_code, body.label, body.service, load_pack().services
    )
    return CareGapTypeOut.model_validate(row)


@router.patch("/care-gap-types/{code}")
def update_care_gap_type(
    code: str, body: CareGapTypeUpdate, db: DbSession, admin: AdminOnly
) -> CareGapTypeOut:
    row = lookups.update_care_gap_type(db, admin.user_id, code, body.label, body.is_active)
    return CareGapTypeOut.model_validate(row)


@router.get("/call-outcome-codes")
def list_outcome_codes(
    db: DbSession,
    _: AnyRole,
    category: OutcomeCategory | None = None,
    include_inactive: bool = False,
) -> list[OutcomeCodeOut]:
    rows = lookups.list_outcome_codes(db, category, include_inactive)
    return [OutcomeCodeOut.model_validate(row) for row in rows]


@router.post("/call-outcome-codes", status_code=201)
def create_outcome_code(body: OutcomeCodeCreate, db: DbSession, admin: AdminOnly) -> OutcomeCodeOut:
    row = lookups.create_outcome_code(
        db, admin.user_id, body.outcome_code, body.category, body.label
    )
    return OutcomeCodeOut.model_validate(row)


@router.patch("/call-outcome-codes/{code}")
def update_outcome_code(
    code: str, body: OutcomeCodeUpdate, db: DbSession, admin: AdminOnly
) -> OutcomeCodeOut:
    row = lookups.update_outcome_code(db, admin.user_id, code, body.label, body.is_active)
    return OutcomeCodeOut.model_validate(row)
