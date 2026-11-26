"""Bookable synthetic slots for the next three weeks, following each care gap's own timetable."""

from datetime import date, datetime, time, timedelta
from typing import Any

CLINIC_NAME = "Northside Primary Care"
CLINIC_LOCATION = f"{CLINIC_NAME}, 45 Oak Avenue"
CLINIC_PROVIDER = "Dr. Chen"
SLOT_MINUTES = 30
DAYS_AHEAD = 21

MON, TUE, WED, THU, FRI = range(5)
# One hospital, but each care gap keeps its own timetable (days of the week, start times), as a
# real hospital's lab, eye clinic and wards do: at a given time some care gaps have a slot and
# others do not. Keep in step with alembic/versions/0022_slots_per_care_gap.py.
TIMETABLE: dict[str, tuple[tuple[int, ...], tuple[time, ...]]] = {
    # The lab draws blood in the morning, every weekday.
    "hba1c_lab": (
        (MON, TUE, WED, THU, FRI),
        (time(8), time(8, 30), time(9), time(9, 30), time(10), time(10, 30)),
    ),
    # The eye clinic runs two days a week.
    "eye_exam": ((TUE, THU), (time(9), time(10), time(11), time(14), time(15))),
    # Kidney screening three days a week.
    "kidney_lab": ((MON, WED, FRI), (time(8), time(9), time(13))),
    # Primary-care follow-up visits, every weekday.
    "primary_care": ((MON, TUE, WED, THU, FRI), (time(9), time(11), time(14), time(16))),
}


def slots_for_day(day: date) -> list[dict[str, Any]]:
    """Every slot the timetable opens on this day, for every care gap."""
    slots = []
    for service, (weekdays, starts) in TIMETABLE.items():
        if day.weekday() not in weekdays:
            continue
        for start in starts:
            end = (datetime.combine(day, start) + timedelta(minutes=SLOT_MINUTES)).time()
            slots.append(
                {
                    "appointment_date": day,
                    "start_time": start,
                    "end_time": end,
                    "provider_name": CLINIC_PROVIDER,
                    "location": CLINIC_LOCATION,
                    "service": service,
                }
            )
    return slots


def build_synthetic_slots(start: date | None = None) -> list[dict[str, Any]]:
    start = start or date.today()
    slots = []
    for offset in range(1, DAYS_AHEAD + 1):
        slots += slots_for_day(start + timedelta(days=offset))
    return slots
