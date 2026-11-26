"""Synthetic patients and their care gaps."""

import csv
import io
from collections.abc import Sequence
from datetime import date, time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp, utc_now
from app.core.errors import ApiError, not_found
from app.outreach.enums import AppRole, CampaignStatus, CareGapStatus, ContactPreference
from app.outreach.models import Campaign, CampaignMember, CareGapType, Patient, PatientCareGap

# The patient's MRN (medical record number). Stored in patients.patient_id, the key every
# other table links to, so only the value's format changed (PT-001 -> MRN-000001 in migration
# 0008, then MRN-001 in migration 0011). Numbers past 999 simply get longer: MRN-1000.
PATIENT_ID_PREFIX = "MRN-"
PATIENT_ID_DIGITS = 3
MAXIMUM_AGE_YEARS = 120


def format_patient_id(number: int) -> str:
    """MRN-001, MRN-002 ... The MRN is a token: it says nothing about the person."""
    return f"{PATIENT_ID_PREFIX}{number:0{PATIENT_ID_DIGITS}d}"


def _patient_number(patient_id: str) -> int | None:
    suffix = patient_id.removeprefix(PATIENT_ID_PREFIX)
    return int(suffix) if suffix.isdigit() else None


def next_patient_id(db: Session) -> str:
    """One more than the highest number in use.

    Reads every id, which is fine for a synthetic cohort of hundreds; a database sequence
    would replace this for real volumes.
    """
    numbers = (_patient_number(patient_id) for patient_id in db.scalars(select(Patient.patient_id)))
    highest = max((number for number in numbers if number is not None), default=0)
    return format_patient_id(highest + 1)


def check_date_of_birth(date_of_birth: date) -> None:
    today = utc_now().date()
    if date_of_birth >= today:
        raise ApiError(422, "invalid_date_of_birth", "Date of birth must be before today")
    if today.year - date_of_birth.year > MAXIMUM_AGE_YEARS:
        raise ApiError(
            422,
            "invalid_date_of_birth",
            f"Date of birth must be within the last {MAXIMUM_AGE_YEARS} years",
        )


def check_calling_window(start: time | None, end: time | None) -> None:
    """Both times or neither (no preference); the window ends after it starts, same day."""
    if (start is None) != (end is None):
        raise ApiError(
            422,
            "incomplete_calling_window",
            "Give both a start and an end for the calling window, or neither",
        )
    if start is not None and end is not None and end <= start:
        raise ApiError(422, "invalid_calling_window", "The calling window must end after it starts")


def _optional_time(value: str | None) -> time | None:
    text = (value or "").strip()
    return time.fromisoformat(text) if text else None


def can_see_identifiers(role: AppRole) -> bool:
    return role is not AppRole.STAFF


def mask_phone(phone_number: str) -> str:
    return f"***-***-{phone_number[-4:]}"


def get_patient(db: Session, patient_id: str) -> Patient:
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise not_found("Patient")
    return patient


def list_patients(
    db: Session,
    language: str | None,
    in_program: bool | None,
    page: int,
    page_size: int,
    search: str | None = None,
) -> tuple[Sequence[Patient], int]:
    query = select(Patient)
    if search:
        # By MRN only (all of it or part, e.g. "12" finds MRN-012 and MRN-112). Names, contact
        # details and birth dates are not searchable.
        query = query.where(Patient.patient_id.icontains(search.strip(), autoescape=True))
    if language is not None:
        query = query.where(Patient.preferred_language == language)
    if in_program is not None:
        query = query.where(Patient.in_diabetes_program == in_program)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Patient.patient_id).offset((page - 1) * page_size).limit(page_size)
    )
    return rows.all(), total


# The agent, reminders and every screen are English only, so every patient is recorded as English.
LANGUAGE = "en"


def create_patient(db: Session, actor_id: str, values: dict[str, Any]) -> Patient:
    values = {**values, "preferred_language": LANGUAGE}
    check_date_of_birth(values["date_of_birth"])
    check_calling_window(values.get("calling_window_start"), values.get("calling_window_end"))
    patient = Patient(patient_id=next_patient_id(db), **values)
    stamp(patient, actor_id)
    db.add(patient)
    log_audit(db, actor_id, "patient.create", "patient", patient.patient_id)
    return patient


ONGOING_CAMPAIGN_STATUSES = (CampaignStatus.APPROVED, CampaignStatus.RUNNING)


def patient_campaigns(db: Session, patient_id: str) -> list[dict[str, str]]:
    """Every campaign the patient is a member of; ongoing (approved or running) first."""
    rows = db.execute(
        select(
            Campaign.campaign_id,
            Campaign.campaign_name,
            Campaign.status,
            CampaignMember.eligibility_status,
            CampaignMember.workflow_status,
        )
        .join(CampaignMember, CampaignMember.campaign_id == Campaign.campaign_id)
        .where(CampaignMember.patient_id == patient_id)
        .order_by(Campaign.start_date.desc())
    ).all()
    entries = [
        {
            "campaign_id": row.campaign_id,
            "campaign_name": row.campaign_name,
            "campaign_status": row.status.value,
            "eligibility_status": row.eligibility_status.value,
            "workflow_status": row.workflow_status.value,
        }
        for row in rows
    ]
    ongoing = {status.value for status in ONGOING_CAMPAIGN_STATUSES}
    return sorted(entries, key=lambda entry: entry["campaign_status"] not in ongoing)


def import_patients_csv(db: Session, actor_id: str, content: str) -> int:
    """Expected columns: first_name, phone_number, date_of_birth, zip_code, and optional others."""
    rows = list(csv.DictReader(io.StringIO(content)))
    for row_number, row in enumerate(rows, start=2):
        try:
            values = {
                "first_name": row["first_name"],
                "last_name": row.get("last_name") or "",
                "hospital": row.get("hospital") or "",
                "phone_number": row["phone_number"],
                "date_of_birth": date.fromisoformat(row["date_of_birth"]),
                "zip_code": row["zip_code"],
                "preferred_language": LANGUAGE,  # English only, whatever the file says
                "contact_preference": ContactPreference(row.get("contact_preference") or "voice"),
                "voice_consent": (row.get("voice_consent") or "").lower() == "true",
                "in_diabetes_program": (row.get("in_diabetes_program") or "true").lower() == "true",
                "calling_window_start": _optional_time(row.get("calling_window_start")),
                "calling_window_end": _optional_time(row.get("calling_window_end")),
            }
        except (KeyError, ValueError) as error:
            raise ApiError(422, "invalid_csv", f"Row {row_number} is invalid") from error
        create_patient(db, actor_id, values)
    return len(rows)


def list_care_gaps(db: Session, patient_id: str) -> Sequence[PatientCareGap]:
    get_patient(db, patient_id)
    query = select(PatientCareGap).where(PatientCareGap.patient_id == patient_id)
    return db.scalars(query).all()


def add_care_gap(
    db: Session, actor_id: str, patient_id: str, care_gap_code: str, due_date: date | None
) -> PatientCareGap:
    get_patient(db, patient_id)
    if db.get(CareGapType, care_gap_code) is None:
        raise ApiError(422, "unknown_care_gap", "This care-gap code does not exist")
    gap = PatientCareGap(patient_id=patient_id, care_gap_code=care_gap_code, due_date=due_date)
    stamp(gap, actor_id)
    db.add(gap)
    db.flush()
    log_audit(db, actor_id, "care_gap.create", "patient_care_gap", gap.care_gap_id)
    return gap


def set_gap_status(
    db: Session, actor_id: str | None, care_gap_id: str, status: CareGapStatus
) -> PatientCareGap:
    gap = db.get(PatientCareGap, care_gap_id)
    if gap is None:
        raise not_found("Care gap")
    gap.status = status
    stamp(gap, actor_id)
    log_audit(db, actor_id, "care_gap.update", "patient_care_gap", care_gap_id, status.value)
    return gap
