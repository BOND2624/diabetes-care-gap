from collections.abc import Sequence
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import AdminOnly, CanManageAppointments, CanViewAppointments, DbSession
from app.api.schemas.appointments import (
    AgentCalendarOut,
    AgentCallbackOut,
    AgentDayOut,
    AgentDayScheduleOut,
    AgentHourOut,
    AgentSlotOut,
    AppointmentCreate,
    AppointmentOut,
    AppointmentUpdate,
    DateAvailabilityOut,
    NextDatesOut,
    ScheduledCallOut,
    SlotCreate,
    SlotOut,
)
from app.conversation.live import service as live_service
from app.core.database import utc_now
from app.core.errors import ApiError
from app.outreach import appointments
from app.outreach.agent_calendar import CALL_SLOT_MINUTES
from app.outreach.agent_calendar import week as calendar_week
from app.outreach.appointments import BookingRequest
from app.outreach.enums import AppointmentStatus, SlotStatus
from app.outreach.models import Appointment, AppointmentSlot, PatientCareGap, WorklistItem
from app.outreach.pack import load_pack
from app.reporting.call_schedule import CallScheduleRow, CallStatus, agent_day, call_schedule
from app.reporting.context import member_context
from app.reporting.scheduling import free_slots, planned_capacity

router = APIRouter(tags=["appointments"])


@router.get("/agent-calendar")
def agent_calendar(
    db: DbSession, _: CanViewAppointments, week_start: date | None = None
) -> AgentCalendarOut:
    """The voice agent's calling hours for the week (Monday to Friday): per hour, the calls it
    placed and the callbacks booked, against the hourly limit from Settings."""
    day = week_start or utc_now().astimezone().date()
    monday = day - timedelta(days=day.weekday())
    cap, hours, days = calendar_week(db, monday)
    items = [item for d in days for h in d.hours for item in h.callbacks]
    context = member_context(db, (item.campaign_member_id for item in items))

    def callback_out(item: WorklistItem) -> AgentCallbackOut:
        member = context.get(item.campaign_member_id)
        return AgentCallbackOut(
            worklist_item_id=item.worklist_item_id,
            patient_id=member.patient_id if member else None,
            patient_name=member.patient_name if member else None,
            reason=item.reason,
            callback_at=item.callback_at,
        )

    return AgentCalendarOut(
        calls_per_hour=cap,
        hours=hours,
        days=[
            AgentDayOut(
                day=d.day,
                hours=[
                    AgentHourOut(
                        hour=h.hour,
                        calls=h.calls,
                        callbacks=[callback_out(item) for item in h.callbacks],
                        used=h.used,
                        free=max(0, cap - h.used),
                    )
                    for h in d.hours
                ],
            )
            for d in days
        ],
    )


@router.get("/call-schedule")
def get_call_schedule(
    db: DbSession,
    _: CanViewAppointments,
    from_date: date | None = None,
    to_date: date | None = None,
    campaign_id: str | None = None,
    status: CallStatus | None = None,
) -> list[ScheduledCallOut]:
    """When the voice agent's calls happen (by default today and the next 6 days): callbacks
    with their times, calls placed, and the next planned outreach run for each patient, with the
    call type and its status. Not the appointment calendar (that is when the patient visits)."""
    today = utc_now().astimezone().date()
    start = from_date or today
    end = to_date or start + timedelta(days=6)
    if end < start:
        raise ApiError(422, "invalid_dates", "The end date is before the start date")
    if (end - start).days > 62:
        raise ApiError(422, "range_too_long", "Choose at most two months")
    rows = call_schedule(db, start, end, utc_now(), _live_members(), campaign_id, status)
    return [_scheduled(row) for row in rows]


@router.get("/call-schedule/day")
def get_agent_day(
    db: DbSession,
    _: CanViewAppointments,
    date: date | None = None,
    campaign_id: str | None = None,
) -> AgentDayScheduleOut:
    """The agent's own schedule for one day, slot by slot (09:00, 09:10, ...): each 10-minute
    slot is free or holds the one call the agent makes then. Every new call is booked into the
    first free slot, so this is what the agent checks before it calls anyone."""
    day = date or utc_now().astimezone().date()
    slots = agent_day(db, day, utc_now(), _live_members(), campaign_id)
    return AgentDayScheduleOut(
        day=day,
        slot_minutes=CALL_SLOT_MINUTES,
        slots=[
            AgentSlotOut(
                starts_at=slot.starts_at,
                free=not slot.calls,
                calls=[_scheduled(row) for row in slot.calls],
            )
            for slot in slots
        ],
    )


def _live_members() -> set[str]:
    return {call.context.campaign_member_id for call in list(live_service._calls.values())}


def _scheduled(row: CallScheduleRow) -> ScheduledCallOut:
    return ScheduledCallOut(
        campaign_member_id=row.call.campaign_member_id,
        patient_id=row.patient_id,
        patient_name=row.patient_name,
        campaign_id=row.campaign_id,
        campaign_name=row.campaign_name,
        scheduled_at=row.call.scheduled_at,
        call_type=row.call.call_type.value,
        status=row.call.status.value,
        worklist_item_id=row.call.worklist_item_id,
        conversation_id=row.call.conversation_id,
        reason=row.call.reason,
    )


@router.get("/appointment-slots/availability")
def slot_availability(
    db: DbSession,
    _: CanViewAppointments,
    from_date: date,
    to_date: date,
    care_gap_codes: Annotated[list[str] | None, Query()] = None,
) -> dict[str, int]:
    """Free slots from `from_date` to `to_date` (inclusive; from tomorrow on).

    With `care_gap_codes` (repeat the parameter), only slots at clinics that offer those visits
    count (an eye-exam campaign is not told about primary-care slots), and the slots that running
    or approved campaigns still need are set aside: `available` is what a new campaign can use.
    """
    if not care_gap_codes:
        total = len(free_slots(db, from_date, to_date))
        return {"available": total, "free_slots": total, "needed_by_other_campaigns": 0}
    services = set()
    for code in care_gap_codes:
        service = appointments.service_for_gap_code(db, code)
        if service is None:
            raise ApiError(422, "unknown_care_gap", f"Unknown care gap: {code}")
        services.add(service)
    planned = planned_capacity(db, from_date, to_date, services)
    return {
        "available": planned.available,
        "free_slots": planned.free_slots,
        "needed_by_other_campaigns": planned.needed_by_other_campaigns,
    }


def _present(db: Session, rows: Sequence[Appointment]) -> list[AppointmentOut]:
    context = member_context(db, (row.campaign_member_id for row in rows))
    gap_codes = {
        gap_id: code
        for gap_id, code in db.execute(
            select(PatientCareGap.care_gap_id, PatientCareGap.care_gap_code).where(
                PatientCareGap.care_gap_id.in_({row.care_gap_id for row in rows})
            )
        )
    }
    presented = []
    for row in rows:
        member = context.get(row.campaign_member_id)
        presented.append(
            AppointmentOut.model_validate(row).model_copy(
                update={
                    "patient_id": member.patient_id if member else None,
                    "patient_name": member.patient_name if member else None,
                    "campaign_id": member.campaign_id if member else None,
                    "campaign_name": member.campaign_name if member else None,
                    "care_gap_code": gap_codes.get(row.care_gap_id),
                }
            )
        )
    return presented


def _service_for(db: Session, care_gap_code: str) -> str:
    service = appointments.service_for_gap_code(db, care_gap_code)
    if service is None:
        raise ApiError(422, "unknown_care_gap", "This care-gap code does not exist")
    return service


@router.get("/appointment-slots/next-dates")
def next_available_dates(
    db: DbSession,
    _: CanViewAppointments,
    care_gap_code: str,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=14)] = 2,
) -> NextDatesOut:
    """The next days (2 by default) that still have a free slot for this care gap, from
    tomorrow, each with how many slots are free: what the chat offers first. Then
    GET /appointment-slots?care_gap_code=..&date=..&status=available lists that day's times."""
    found = appointments.available_dates(
        db, _service_for(db, care_gap_code), from_date, to_date, limit
    )
    return NextDatesOut(
        care_gap_code=care_gap_code,
        dates=[DateAvailabilityOut(date=day.day, available_slot_count=day.count) for day in found],
    )


@router.get("/appointment-slots")
def list_slots(
    db: DbSession,
    _: CanViewAppointments,
    date: date | None = None,
    status: SlotStatus | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    care_gap_code: str | None = None,
    service: str | None = None,
) -> list[SlotOut]:
    """Slots as they are right now (expired holds are released first).

    `care_gap_code` keeps only slots at clinics that offer that visit; `service` keeps one kind
    of clinic (the slot calendar's filter). `from_date`/`to_date` are inclusive.
    """
    if care_gap_code is not None:
        gap_service = _service_for(db, care_gap_code)
        if service is not None and service != gap_service:
            return []
        service = gap_service
    elif service is not None and service not in load_pack().services:
        raise ApiError(422, "unknown_service", "There is no such service")
    rows = appointments.list_slots(db, date, status, from_date, to_date, service)
    return _with_bookings(db, rows)


def _with_bookings(db: Session, rows: Sequence[AppointmentSlot]) -> list[SlotOut]:
    """Adds, for each booked slot, whose visit it is and whether the agent or a person booked it.

    A cancelled appointment freed its slot, so it never counts.
    """
    booked_ids = {row.slot_id for row in rows if row.slot_status is SlotStatus.BOOKED}
    visits = {}
    if booked_ids:
        query = (
            select(Appointment)
            .where(
                Appointment.slot_id.in_(booked_ids),
                Appointment.status != AppointmentStatus.CANCELLED,
            )
            .order_by(Appointment.updated_at)
        )
        # A slot holds one visit that is not cancelled; should there be more, the latest wins.
        visits = {visit.slot_id: visit for visit in db.scalars(query)}
    context = member_context(db, (visit.campaign_member_id for visit in visits.values()))
    gap_ids = {visit.care_gap_id for visit in visits.values()}
    gap_codes = (
        dict(
            db.execute(
                select(PatientCareGap.care_gap_id, PatientCareGap.care_gap_code).where(
                    PatientCareGap.care_gap_id.in_(gap_ids)
                )
            ).all()
        )
        if gap_ids
        else {}
    )
    labels = load_pack().services
    presented = []
    for row in rows:
        slot = SlotOut.model_validate(row).model_copy(
            update={"service_label": labels.get(row.service, row.service)}
        )
        visit = visits.get(row.slot_id)
        if visit is not None:
            member = context.get(visit.campaign_member_id)
            slot = slot.model_copy(
                update={
                    "patient_id": member.patient_id if member else None,
                    "booked_by": "voice_agent" if visit.booked_in_conversation_id else "staff",
                    "care_gap_code": gap_codes.get(visit.care_gap_id),
                }
            )
        presented.append(slot)
    return presented


@router.post("/appointment-slots", status_code=201)
def add_slot(body: SlotCreate, db: DbSession, admin: AdminOnly) -> SlotOut:
    if body.service not in load_pack().services:
        raise ApiError(422, "unknown_service", "There is no such service")
    slot = appointments.add_slot(db, admin.user_id, body.model_dump())
    db.flush()
    return SlotOut.model_validate(slot)


@router.post("/appointment-slots/{slot_id}/reserve")
def reserve_slot(slot_id: str, db: DbSession, principal: CanManageAppointments) -> SlotOut:
    return SlotOut.model_validate(appointments.reserve_slot(db, principal.user_id, slot_id))


@router.post("/appointments", status_code=201)
def book_appointment(
    body: AppointmentCreate, db: DbSession, principal: CanManageAppointments
) -> AppointmentOut:
    request = BookingRequest(**body.model_dump())
    return _present(db, [appointments.book(db, principal.user_id, request)])[0]


@router.get("/appointments")
def list_appointments(
    db: DbSession,
    _: CanViewAppointments,
    status: AppointmentStatus | None = None,
    patient_id: str | None = None,
    care_gap_code: str | None = None,
) -> list[AppointmentOut]:
    """`care_gap_code` is a filter for the screen (only that care gap's visits); it never
    changes which care gap a visit is for."""
    if care_gap_code is not None:
        _service_for(db, care_gap_code)  # an unknown code is a 422, not an empty list
    return _present(db, appointments.list_appointments(db, status, patient_id, care_gap_code))


@router.patch("/appointments/{appointment_id}")
def update_appointment(
    appointment_id: str, body: AppointmentUpdate, db: DbSession, principal: CanManageAppointments
) -> AppointmentOut:
    row = appointments.change_status(db, principal.user_id, appointment_id, body.status)
    return _present(db, [row])[0]
