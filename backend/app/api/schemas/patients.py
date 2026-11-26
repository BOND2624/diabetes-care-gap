from datetime import date, time

from pydantic import BaseModel

from app.api.schemas.common import OrmModel
from app.outreach.enums import CareGapStatus, ContactPreference


class PatientOut(BaseModel):
    patient_id: str  # the MRN
    first_name: str
    last_name: str = ""
    full_name: str = ""
    hospital: str = ""
    phone_number: str  # masked for the staff role
    date_of_birth: str  # masked for the staff role
    zip_code: str
    preferred_language: str
    contact_preference: ContactPreference
    voice_consent: bool
    in_diabetes_program: bool
    # The patient's preferred calling hours; both null when they have no preference.
    calling_window_start: time | None = None
    calling_window_end: time | None = None


class PatientCreate(BaseModel):
    first_name: str
    last_name: str = ""
    hospital: str = ""
    phone_number: str
    date_of_birth: date
    zip_code: str
    preferred_language: str = "en"
    contact_preference: ContactPreference = ContactPreference.VOICE
    voice_consent: bool = False
    in_diabetes_program: bool = True
    calling_window_start: time | None = None
    calling_window_end: time | None = None


class ImportResult(BaseModel):
    imported: int


class PatientCampaignOut(BaseModel):
    """A campaign this patient is a member of, for the patient record."""

    campaign_id: str
    campaign_name: str
    campaign_status: str
    eligibility_status: str
    workflow_status: str


class CareGapOut(OrmModel):
    care_gap_id: str
    patient_id: str
    care_gap_code: str
    status: CareGapStatus
    due_date: date | None


class CareGapCreate(BaseModel):
    care_gap_code: str
    due_date: date | None = None


class CareGapUpdate(BaseModel):
    status: CareGapStatus
