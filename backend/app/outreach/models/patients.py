"""Synthetic patients and their care gaps. patient_id is the tokenized identifier."""

from datetime import date, time

from sqlalchemy import Boolean, Date, ForeignKey, String, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import AuditColumns, Base, enum_column, new_id
from app.outreach.enums import CareGapStatus, ContactPreference


class CareGapType(AuditColumns, Base):
    __tablename__ = "care_gap_types"

    care_gap_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    label: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # The service whose slots close this gap (pack service code). For now every gap is booked at
    # the one clinic, Northside Primary Care (primary_care).
    service: Mapped[str] = mapped_column(String(40))


class Patient(AuditColumns, Base):
    __tablename__ = "patients"

    patient_id: Mapped[str] = mapped_column(String(36), primary_key=True)  # the MRN
    first_name: Mapped[str] = mapped_column(String(100))  # the call greeting uses it
    last_name: Mapped[str] = mapped_column(String(100), default="", server_default="")
    # The patient's home hospital, shown to staff working the worklist.
    hospital: Mapped[str] = mapped_column(String(200), default="", server_default="")
    phone_number: Mapped[str] = mapped_column(String(30))
    date_of_birth: Mapped[date] = mapped_column(Date)
    zip_code: Mapped[str] = mapped_column(String(10))
    preferred_language: Mapped[str] = mapped_column(String(10), default="en", index=True)
    contact_preference: Mapped[ContactPreference] = mapped_column(enum_column(ContactPreference))
    voice_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    in_diabetes_program: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # When the patient prefers to be called (clinic local time). Both empty: any time inside the
    # campaign's window. A call needs both windows to be open.
    calling_window_start: Mapped[time | None] = mapped_column(Time)
    calling_window_end: Mapped[time | None] = mapped_column(Time)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class PatientCareGap(AuditColumns, Base):
    __tablename__ = "patient_care_gaps"

    care_gap_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    care_gap_code: Mapped[str] = mapped_column(ForeignKey("care_gap_types.care_gap_code"))
    status: Mapped[CareGapStatus] = mapped_column(
        enum_column(CareGapStatus), default=CareGapStatus.OPEN
    )
    due_date: Mapped[date | None] = mapped_column(Date)
