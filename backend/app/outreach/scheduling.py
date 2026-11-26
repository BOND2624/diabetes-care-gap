"""Opening more appointment slots when a campaign has more patients than free slots."""

from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp
from app.core.errors import ApiError
from app.outreach.appointments import first_bookable_day
from app.outreach.models import AppointmentSlot

SLOT_MINUTES = 30
FIRST_START = time(8, 0)
LAST_START = time(16, 30)


def _start_times() -> list[time]:
    times = []
    moment = datetime.combine(date.min, FIRST_START)
    while moment.time() <= LAST_START:
        times.append(moment.time())
        moment += timedelta(minutes=SLOT_MINUTES)
    return times


def add_slots_in_range(
    db: Session,
    actor_id: str,
    start: date,
    end: date,
    count: int,
    campaign_id: str,
    service: str,
) -> int:
    """Adds up to `count` slots of one service on weekdays from tomorrow (or `start`) to `end`.

    New slots use the clinics that already offer that service, at the earliest free half hour
    from 08:00 to 16:30, never at a time that service already has a slot (other care gaps run
    side by side at the same times).
    """
    clinics = db.execute(
        select(AppointmentSlot.provider_name, AppointmentSlot.location)
        .where(AppointmentSlot.service == service)
        .distinct()
        .order_by(AppointmentSlot.provider_name, AppointmentSlot.location)
    ).all()
    if not clinics:
        raise ApiError(
            409, "no_clinics", "No clinic offers this service yet; add a first slot for one"
        )
    first_day = max(start, first_bookable_day())
    if first_day > end:
        raise ApiError(409, "campaign_dates_passed", "The campaign has no days left to schedule")

    taken = {
        (row.appointment_date, row.start_time, row.provider_name)
        for row in db.execute(
            select(
                AppointmentSlot.appointment_date,
                AppointmentSlot.start_time,
                AppointmentSlot.provider_name,
            ).where(
                AppointmentSlot.service == service,
                AppointmentSlot.appointment_date >= first_day,
                AppointmentSlot.appointment_date <= end,
            )
        )
    }
    added = 0
    day = first_day
    while day <= end and added < count:
        if day.weekday() < 5:
            for start_time in _start_times():
                for provider_name, location in clinics:
                    if added >= count or (day, start_time, provider_name) in taken:
                        continue
                    end_time = (
                        datetime.combine(day, start_time) + timedelta(minutes=SLOT_MINUTES)
                    ).time()
                    slot = AppointmentSlot(
                        appointment_date=day,
                        start_time=start_time,
                        end_time=end_time,
                        provider_name=provider_name,
                        location=location,
                        service=service,
                    )
                    stamp(slot, actor_id)
                    db.add(slot)
                    taken.add((day, start_time, provider_name))
                    added += 1
        day += timedelta(days=1)
    if added == 0:
        raise ApiError(409, "no_free_times", "Every half hour in the campaign dates is taken")
    log_audit(db, actor_id, "slots.add", "campaign", campaign_id, f"{added} {service} slots added")
    return added
