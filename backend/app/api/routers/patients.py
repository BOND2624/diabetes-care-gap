from fastapi import APIRouter, UploadFile

from app.access.identity import Principal
from app.api.dependencies import (
    CanAddPatients,
    CanUpdateCareGaps,
    CanViewPatients,
    DbSession,
    Paging,
)
from app.api.schemas.common import Page
from app.api.schemas.outreach import CallHistoryEntry
from app.api.schemas.patients import (
    CareGapCreate,
    CareGapOut,
    CareGapUpdate,
    ImportResult,
    PatientCampaignOut,
    PatientCreate,
    PatientOut,
)
from app.outreach import patients
from app.outreach.models import Patient
from app.reporting.call_history import call_history

router = APIRouter(tags=["patients"])


def _present(patient: Patient, principal: Principal) -> PatientOut:
    show_identifiers = patients.can_see_identifiers(principal.role)
    return PatientOut(
        patient_id=patient.patient_id,
        first_name=patient.first_name,
        last_name=patient.last_name,
        full_name=patient.full_name,
        hospital=patient.hospital,
        phone_number=(
            patient.phone_number if show_identifiers else patients.mask_phone(patient.phone_number)
        ),
        date_of_birth=patient.date_of_birth.isoformat() if show_identifiers else "****-**-**",
        zip_code=patient.zip_code,
        preferred_language=patient.preferred_language,
        contact_preference=patient.contact_preference,
        voice_consent=patient.voice_consent,
        in_diabetes_program=patient.in_diabetes_program,
        calling_window_start=patient.calling_window_start,
        calling_window_end=patient.calling_window_end,
    )


@router.get("/patients")
def list_patients(
    db: DbSession,
    principal: CanViewPatients,
    paging: Paging,
    language: str | None = None,
    in_program: bool | None = None,
    search: str | None = None,
) -> Page[PatientOut]:
    rows, total = patients.list_patients(
        db, language, in_program, paging.page, paging.page_size, search
    )
    items = [_present(row, principal) for row in rows]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("/patients", status_code=201)
def create_patient(body: PatientCreate, db: DbSession, principal: CanAddPatients) -> PatientOut:
    row = patients.create_patient(db, principal.user_id, body.model_dump())
    return _present(row, principal)


@router.post("/patients/import")
async def import_patients(
    file: UploadFile, db: DbSession, principal: CanAddPatients
) -> ImportResult:
    content = (await file.read()).decode("utf-8-sig")
    return ImportResult(imported=patients.import_patients_csv(db, principal.user_id, content))


@router.get("/patients/{patient_id}")
def get_patient(patient_id: str, db: DbSession, principal: CanViewPatients) -> PatientOut:
    return _present(patients.get_patient(db, patient_id), principal)


@router.get("/patients/{patient_id}/campaigns")
def list_patient_campaigns(
    patient_id: str, db: DbSession, _: CanViewPatients
) -> list[PatientCampaignOut]:
    """The campaigns this patient belongs to, ongoing ones first."""
    patients.get_patient(db, patient_id)
    return [PatientCampaignOut(**row) for row in patients.patient_campaigns(db, patient_id)]


@router.get("/patients/{patient_id}/care-gaps")
def list_care_gaps(patient_id: str, db: DbSession, _: CanViewPatients) -> list[CareGapOut]:
    return [CareGapOut.model_validate(gap) for gap in patients.list_care_gaps(db, patient_id)]


@router.get("/patients/{patient_id}/call-history")
def get_call_history(patient_id: str, db: DbSession, _: CanViewPatients) -> list[CallHistoryEntry]:
    """Every call to this patient, newest first, with summary, barriers and escalations."""
    patients.get_patient(db, patient_id)
    return [CallHistoryEntry(**entry) for entry in call_history(db, patient_id)]


@router.post("/patients/{patient_id}/care-gaps", status_code=201)
def add_care_gap(
    patient_id: str, body: CareGapCreate, db: DbSession, principal: CanAddPatients
) -> CareGapOut:
    gap = patients.add_care_gap(
        db, principal.user_id, patient_id, body.care_gap_code, body.due_date
    )
    return CareGapOut.model_validate(gap)


@router.patch("/care-gaps/{care_gap_id}")
def update_care_gap(
    care_gap_id: str, body: CareGapUpdate, db: DbSession, principal: CanUpdateCareGaps
) -> CareGapOut:
    gap = patients.set_gap_status(db, principal.user_id, care_gap_id, body.status)
    return CareGapOut.model_validate(gap)
