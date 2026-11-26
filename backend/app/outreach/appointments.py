"""Slots and booking. Booking changes several tables, so it all happens in one transaction."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp, utc_now
from app.core.errors import ApiError, not_found
from app.outreach.enums import (
    AppointmentStatus,
    CareGapStatus,
    SlotStatus,
    VisitMode,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CampaignCareGap,
    CampaignMember,
    CareGapType,
    Conversation,
    PatientCareGap,
    WorklistItem,
)
from app.outreach.outcomes import NewOutcome, record_outcomes

HOLD_MINUTES = 3
ACTIVE_STATUSES = (AppointmentStatus.PENDING, AppointmentStatus.BOOKED)
CALLBACK_NOT_NEEDED = "Visit booked: the agent's callback is no longer needed"


def slot_start(slot: AppointmentSlot) -> datetime:
    """When a slot starts, as UTC. Slot times are clinic local time (the server's clock).

    Stored as UTC like every other time in the database: SQLite drops the offset, so a local
    time would be read back hours off on a server that is not on UTC.
    """
    return datetime.combine(slot.appointment_date, slot.start_time).astimezone().astimezone(UTC)


@dataclass(frozen=True)
class BookingRequest:
    campaign_member_id: str
    care_gap_id: str
    slot_id: str
    visit_mode: VisitMode
    conversation_id: str | None = None


def release_expired_holds(db: Session) -> None:
    cutoff = utc_now() - timedelta(minutes=HOLD_MINUTES)
    db.execute(
        update(AppointmentSlot)
        .where(
            AppointmentSlot.slot_status == SlotStatus.RESERVED,
            AppointmentSlot.updated_at < cutoff,
        )
        .values(slot_status=SlotStatus.AVAILABLE)
    )


def first_bookable_day() -> date:
    """Visits are offered from tomorrow (clinic local date): never today, never the past."""
    return utc_now().astimezone().date() + timedelta(days=1)


def service_for_gap_code(db: Session, care_gap_code: str) -> str | None:
    """The service whose slots close this kind of care gap."""
    gap_type = db.get(CareGapType, care_gap_code)
    return gap_type.service if gap_type is not None else None


def list_slots(
    db: Session,
    on_date: date | None,
    status: SlotStatus | None,
    from_date: date | None = None,
    to_date: date | None = None,
    service: str | None = None,
) -> Sequence[AppointmentSlot]:
    release_expired_holds(db)
    query = select(AppointmentSlot)
    if from_date is not None:
        query = query.where(AppointmentSlot.appointment_date >= from_date)
    if to_date is not None:
        query = query.where(AppointmentSlot.appointment_date <= to_date)
    if on_date is not None:
        query = query.where(AppointmentSlot.appointment_date == on_date)
    if status is not None:
        query = query.where(AppointmentSlot.slot_status == status)
    if service is not None:
        query = query.where(AppointmentSlot.service == service)
    return db.scalars(
        query.order_by(
            AppointmentSlot.appointment_date, AppointmentSlot.start_time, AppointmentSlot.slot_id
        )
    ).all()


@dataclass(frozen=True)
class DateAvailability:
    day: date
    slots: list[AppointmentSlot]

    @property
    def count(self) -> int:
        return len(self.slots)


def available_dates(
    db: Session,
    service: str,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = 2,
) -> list[DateAvailability]:
    """The next `limit` days that still have a free slot of this service, from tomorrow (or
    `from_date`, if later), each with its free slots in time order. A slot that has already
    started is never offered."""
    start = max(from_date, first_bookable_day()) if from_date else first_bookable_day()
    if to_date is not None and to_date < start:
        return []
    days: dict[date, list[AppointmentSlot]] = {}
    for slot in list_slots(db, None, SlotStatus.AVAILABLE, start, to_date, service):
        if slot.appointment_date not in days and len(days) >= limit:
            break
        days.setdefault(slot.appointment_date, []).append(slot)
    return [DateAvailability(day, slots) for day, slots in days.items()]


def add_slot(db: Session, actor_id: str | None, values: dict[str, object]) -> AppointmentSlot:
    slot = AppointmentSlot(**values)
    stamp(slot, actor_id)
    db.add(slot)
    return slot


def _take_slot(
    db: Session,
    actor_id: str | None,
    slot_id: str,
    allowed: tuple[SlotStatus, ...],
    target: SlotStatus,
) -> AppointmentSlot:
    """Conditional UPDATE: of two simultaneous requests, only one can match the row."""
    changed = db.execute(
        update(AppointmentSlot)
        .where(AppointmentSlot.slot_id == slot_id, AppointmentSlot.slot_status.in_(allowed))
        .values(slot_status=target, updated_by=actor_id, updated_at=utc_now())
    )
    if changed.rowcount != 1:
        if db.get(AppointmentSlot, slot_id) is None:
            raise not_found("Slot")
        raise ApiError(409, "slot_unavailable", "This slot is no longer available")
    slot = db.get(AppointmentSlot, slot_id)
    db.refresh(slot)
    return slot


def _ensure_slot_in_future(db: Session, slot_id: str) -> None:
    """A slot that has already started can never be offered, held or booked."""
    slot = db.get(AppointmentSlot, slot_id)
    if slot is None:
        raise not_found("Slot")
    starts = datetime.combine(slot.appointment_date, slot.start_time).astimezone()
    if starts <= utc_now():
        raise ApiError(409, "slot_in_past", "This slot has already passed")


def reserve_slot(db: Session, actor_id: str | None, slot_id: str) -> AppointmentSlot:
    release_expired_holds(db)
    _ensure_slot_in_future(db, slot_id)
    return _take_slot(db, actor_id, slot_id, (SlotStatus.AVAILABLE,), SlotStatus.RESERVED)


def _ensure_no_duplicate(db: Session, care_gap_id: str) -> None:
    existing = db.scalar(
        select(Appointment.appointment_id).where(
            Appointment.care_gap_id == care_gap_id, Appointment.status.in_(ACTIVE_STATUSES)
        )
    )
    if existing is not None:
        raise ApiError(409, "duplicate_appointment", "This care gap already has an appointment")


def _ensure_gap_belongs_to_member(db: Session, request: BookingRequest) -> PatientCareGap:
    member = db.get(CampaignMember, request.campaign_member_id)
    gap = db.get(PatientCareGap, request.care_gap_id)
    if member is None or gap is None:
        raise not_found("Campaign member or care gap")
    if gap.patient_id != member.patient_id:
        raise ApiError(422, "gap_member_mismatch", "This care gap is for a different patient")
    return gap


def _ensure_slot_offers_the_service(db: Session, gap: PatientCareGap, slot_id: str) -> None:
    """A visit is only booked into a slot whose clinic offers it (today one clinic offers all)."""
    slot = db.get(AppointmentSlot, slot_id)
    if slot is None:
        raise not_found("Slot")
    needed = service_for_gap_code(db, gap.care_gap_code)
    if needed != slot.service:
        raise ApiError(
            422,
            "wrong_service",
            "This slot is not for this kind of visit; choose a time for this care gap",
        )


def _lock_gap(db: Session, care_gap_id: str) -> None:
    """Two bookings for the same care gap at once (agent and staff, two tabs) must not both
    pass the one-appointment check: on PostgreSQL the second waits here for the first to commit.
    SQLite takes one writer at a time anyway."""
    db.execute(
        select(PatientCareGap.care_gap_id)
        .where(PatientCareGap.care_gap_id == care_gap_id)
        .with_for_update()
    )


def book(db: Session, actor_id: str | None, request: BookingRequest) -> Appointment:
    gap = _ensure_gap_belongs_to_member(db, request)
    _lock_gap(db, request.care_gap_id)
    _ensure_no_duplicate(db, request.care_gap_id)
    _ensure_slot_in_future(db, request.slot_id)
    _ensure_slot_offers_the_service(db, gap, request.slot_id)
    slot = _take_slot(
        db,
        actor_id,
        request.slot_id,
        (SlotStatus.AVAILABLE, SlotStatus.RESERVED),
        SlotStatus.BOOKED,
    )
    appointment = Appointment(
        campaign_member_id=request.campaign_member_id,
        care_gap_id=request.care_gap_id,
        slot_id=slot.slot_id,
        appointment_start=slot_start(slot),
        visit_mode=request.visit_mode,
        status=AppointmentStatus.BOOKED,
        confirmation_id=f"CONF-{uuid4().hex[:10].upper()}",
        booked_in_conversation_id=request.conversation_id,
    )
    stamp(appointment, actor_id)
    db.add(appointment)
    gap.status = CareGapStatus.APPOINTMENT_PENDING
    stamp(gap, actor_id)
    db.flush()
    if request.conversation_id is not None:
        _record_booking_outcomes(db, actor_id, request)
    log_audit(db, actor_id, "appointment.book", "appointment", appointment.appointment_id)
    _release_callbacks_no_longer_needed(db, actor_id, request.campaign_member_id)
    return appointment


def _release_callbacks_no_longer_needed(
    db: Session, actor_id: str | None, campaign_member_id: str
) -> None:
    """Once a booking leaves the patient no open care gap the campaign targets, the agent will
    not make their booked callback (there is nothing left to call about), so it frees its place
    in the agent's calendar. Callbacks without a time (for a person to arrange) are left alone."""
    member = db.get(CampaignMember, campaign_member_id)
    if member is None:
        return
    still_open = db.scalar(
        select(PatientCareGap.care_gap_id)
        .join(
            CampaignCareGap,
            CampaignCareGap.care_gap_code == PatientCareGap.care_gap_code,
        )
        .where(
            CampaignCareGap.campaign_id == member.campaign_id,
            PatientCareGap.patient_id == member.patient_id,
            PatientCareGap.status == CareGapStatus.OPEN,
        )
        .limit(1)
    )
    if still_open is not None:
        return
    callbacks = db.scalars(
        select(WorklistItem).where(
            WorklistItem.campaign_member_id == campaign_member_id,
            WorklistItem.item_type == WorklistItemType.CALLBACK,
            WorklistItem.status != WorklistStatus.RESOLVED,
            WorklistItem.callback_at.is_not(None),
        )
    ).all()
    for item in callbacks:
        item.status = WorklistStatus.RESOLVED
        item.resolution_notes = CALLBACK_NOT_NEEDED
        stamp(item, actor_id)
        log_audit(
            db, actor_id, "worklist.callback_released", "worklist_item", item.worklist_item_id
        )


def _record_booking_outcomes(db: Session, actor_id: str | None, request: BookingRequest) -> None:
    conversation = db.get(Conversation, request.conversation_id)
    if conversation is None:
        raise not_found("Conversation")
    record_outcomes(
        db,
        actor_id,
        conversation.attempt_id,
        [
            NewOutcome("GAP_APPT_PENDING", care_gap_id=request.care_gap_id),
            NewOutcome("APPT_BOOKED", is_primary=True, next_action="Send reminders"),
        ],
        conversation.conversation_id,
    )


def list_appointments(
    db: Session,
    status: AppointmentStatus | None,
    patient_id: str | None,
    care_gap_code: str | None = None,
) -> Sequence[Appointment]:
    """`care_gap_code` keeps the visits for that care gap only (a filter for the screen: it
    never changes which care gap a visit is for)."""
    query = select(Appointment)
    if status is not None:
        query = query.where(Appointment.status == status)
    if patient_id is not None:
        query = query.join(
            CampaignMember,
            CampaignMember.campaign_member_id == Appointment.campaign_member_id,
        ).where(CampaignMember.patient_id == patient_id)
    if care_gap_code is not None:
        query = query.join(
            PatientCareGap, PatientCareGap.care_gap_id == Appointment.care_gap_id
        ).where(PatientCareGap.care_gap_code == care_gap_code)
    return db.scalars(query.order_by(Appointment.appointment_start)).all()


def _ensure_visit_time_passed(db: Session, appointment: Appointment) -> None:
    """Attended or missed can only be known once the visit time has come."""
    slot = db.get(AppointmentSlot, appointment.slot_id)
    if slot is None:
        return
    starts = datetime.combine(slot.appointment_date, slot.start_time).astimezone()
    if starts > utc_now():
        raise ApiError(
            409,
            "visit_not_yet",
            "This visit has not happened yet: mark it attended or missed after its time",
        )


def _free_slot(db: Session, actor_id: str | None, appointment: Appointment) -> None:
    """A cancelled visit gives its time back, unless another active visit holds the slot. A
    slot already out of step (not booked) never blocks the cancellation itself."""
    other = db.scalar(
        select(Appointment.appointment_id).where(
            Appointment.slot_id == appointment.slot_id,
            Appointment.appointment_id != appointment.appointment_id,
            Appointment.status.in_(ACTIVE_STATUSES),
        )
    )
    if other is not None:
        return
    db.execute(
        update(AppointmentSlot)
        .where(
            AppointmentSlot.slot_id == appointment.slot_id,
            AppointmentSlot.slot_status != SlotStatus.AVAILABLE,
        )
        .values(slot_status=SlotStatus.AVAILABLE, updated_by=actor_id, updated_at=utc_now())
    )
    slot = db.get(AppointmentSlot, appointment.slot_id)
    if slot is not None:
        db.refresh(slot)


def change_status(
    db: Session, actor_id: str, appointment_id: str, status: AppointmentStatus
) -> Appointment:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise not_found("Appointment")
    if appointment.status not in ACTIVE_STATUSES:
        raise ApiError(409, "appointment_finished", "This appointment can no longer change")
    if status in (AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW):
        _ensure_visit_time_passed(db, appointment)
    gap = db.get(PatientCareGap, appointment.care_gap_id)
    if status is AppointmentStatus.CANCELLED:
        _free_slot(db, actor_id, appointment)
        if gap is not None:
            gap.status = CareGapStatus.OPEN
    if status is AppointmentStatus.COMPLETED and gap is not None:
        gap.status = CareGapStatus.CLOSED
    if status is AppointmentStatus.NO_SHOW and gap is not None:
        gap.status = CareGapStatus.OPEN
    if gap is not None:
        stamp(gap, actor_id)
    appointment.status = status
    stamp(appointment, actor_id)
    log_audit(db, actor_id, "appointment.update", "appointment", appointment_id, status.value)
    return appointment
