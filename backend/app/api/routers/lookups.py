from fastapi import APIRouter

from app.api.dependencies import AnyRole, DbSession
from app.api.schemas.lookups import (
    CareGapTypeOut,
)
from app.outreach import lookups

router = APIRouter(tags=["lookups"])


@router.get("/care-gap-types")
def list_care_gap_types(
    db: DbSession, _: AnyRole, include_inactive: bool = False
) -> list[CareGapTypeOut]:
    rows = lookups.list_care_gap_types(db, include_inactive)
    return [CareGapTypeOut.model_validate(row) for row in rows]
