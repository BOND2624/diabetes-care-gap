"""Bookable slots and booked appointments."""

from datetime import date, datetime, time

from sqlalchemy import Date, DateTime, ForeignKey, String, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import AuditColumns, Base, enum_column, new_id
from app.outreach.enums import AppointmentStatus, SlotStatus, VisitMode


class AppointmentSlot(AuditColumns, Base):
    __tablename__ = "appointment_slots"

    slot_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    appointment_date: Mapped[date] = mapped_column(Date, index=True)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    provider_name: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(String(300))
    # What the clinic offers in this slot (pack service code, e.g. primary_care). Only care gaps
    # of that service can be booked into it.
    service: Mapped[str] = mapped_column(String(40), index=True)
    slot_status: Mapped[SlotStatus] = mapped_column(
        enum_column(SlotStatus), default=SlotStatus.AVAILABLE, index=True
    )


class Appointment(AuditColumns, Base):
    __tablename__ = "appointments"

    appointment_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_member_id: Mapped[str] = mapped_column(
        ForeignKey("campaign_members.campaign_member_id"), index=True
    )
    care_gap_id: Mapped[str] = mapped_column(ForeignKey("patient_care_gaps.care_gap_id"))
    # Added to the shared design: cancelling must find the slot to release it.
    slot_id: Mapped[str] = mapped_column(ForeignKey("appointment_slots.slot_id"))
    appointment_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    visit_mode: Mapped[VisitMode] = mapped_column(enum_column(VisitMode))
    status: Mapped[AppointmentStatus] = mapped_column(
        enum_column(AppointmentStatus), default=AppointmentStatus.BOOKED
    )
    confirmation_id: Mapped[str] = mapped_column(String(40), unique=True)
    booked_in_conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.conversation_id")
    )
    # The day-before reminder: when it went out and how (sms or voice). Empty until sent.
    reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminder_channel: Mapped[str | None] = mapped_column(String(10))
