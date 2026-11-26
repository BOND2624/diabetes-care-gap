
from app.api.schemas.common import OrmModel


class CareGapTypeOut(OrmModel):
    care_gap_code: str
    label: str
    is_active: bool
    service: str  # the appointment service whose slots close this gap
