from pydantic import BaseModel

from app.api.schemas.common import OrmModel
from app.outreach.enums import OutcomeCategory


class CareGapTypeOut(OrmModel):
    care_gap_code: str
    label: str
    is_active: bool
    service: str  # the appointment service whose slots close this gap


class CareGapTypeCreate(BaseModel):
    care_gap_code: str
    label: str
    service: str


class CareGapTypeUpdate(BaseModel):
    label: str | None = None
    is_active: bool | None = None


class OutcomeCodeOut(OrmModel):
    outcome_code: str
    category: OutcomeCategory
    label: str
    is_active: bool


class OutcomeCodeCreate(BaseModel):
    outcome_code: str
    category: OutcomeCategory
    label: str


class OutcomeCodeUpdate(BaseModel):
    label: str | None = None
    is_active: bool | None = None
