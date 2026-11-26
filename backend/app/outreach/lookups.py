"""Care-gap types and outcome codes: the lookups behind dropdowns and validation."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.outreach.models import CareGapType


def list_care_gap_types(db: Session, include_inactive: bool = False) -> list[CareGapType]:
    query = select(CareGapType).order_by(CareGapType.care_gap_code)
    if not include_inactive:
        query = query.where(CareGapType.is_active)
    return list(db.scalars(query))
