"""one hospital, its own slots for each care gap

Revision ID: 0022
Revises: 0021

Data only, no schema change. Northside Primary Care stays the one hospital, but it runs every care
gap side by side: two patients can be booked at the same date and time when their visits are for
different care gaps (the lab and the eye clinic work at the same time). So each care gap gets its
own slots, through appointment_slots.service:
  care_gap_types     A1c -> hba1c_lab, Eye -> eye_exam, KED -> kidney_lab, PCP -> primary_care
  appointment_slots  a slot that holds (or held) a visit takes the service of that visit's care
                     gap. The free slots still to come are replaced by each care gap's own
                     timetable (its days and times), over the same days: at a given time some care
                     gaps have a slot and others do not. Visits keep their slots.
The downgrade removes the added free slots and puts everything back on primary_care.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4

import sqlalchemy as sa

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SERVICE_FOR_GAP = {
    "A1c": "hba1c_lab",
    "Eye": "eye_exam",
    "KED": "kidney_lab",
    "PCP": "primary_care",
}
SERVICES = tuple(SERVICE_FOR_GAP.values())
MON, TUE, WED, THU, FRI = range(5)
# Each care gap's own days and start times (a copy of the pack's TIMETABLE in
# app/domains/diabetes_care_gaps/seed/synthetic_slots.py: migrations do not import app code).
TIMETABLE = {
    "hba1c_lab": (
        (MON, TUE, WED, THU, FRI),
        (time(8), time(8, 30), time(9), time(9, 30), time(10), time(10, 30)),
    ),
    "eye_exam": ((TUE, THU), (time(9), time(10), time(11), time(14), time(15))),
    "kidney_lab": ((MON, WED, FRI), (time(8), time(9), time(13))),
    "primary_care": ((MON, TUE, WED, THU, FRI), (time(9), time(11), time(14), time(16))),
}


def upgrade() -> None:
    bind = op.get_bind()
    for code, service in SERVICE_FOR_GAP.items():
        bind.execute(
            sa.text("UPDATE care_gap_types SET service = :service WHERE care_gap_code = :code"),
            {"service": service, "code": code},
        )
    # A slot with a visit belongs to that visit's care gap (the latest visit, if several).
    booked = bind.execute(
        sa.text(
            "SELECT a.slot_id, t.service FROM appointments a "
            "JOIN patient_care_gaps g ON g.care_gap_id = a.care_gap_id "
            "JOIN care_gap_types t ON t.care_gap_code = g.care_gap_code "
            "ORDER BY a.updated_at"
        )
    ).all()
    for slot_id, service in dict(booked).items():
        bind.execute(
            sa.text("UPDATE appointment_slots SET service = :service WHERE slot_id = :slot_id"),
            {"service": service, "slot_id": slot_id},
        )
    # Free slots still to come are replaced by each care gap's own timetable over the same days.
    today = date.today()
    last = bind.execute(sa.text("SELECT MAX(appointment_date) FROM appointment_slots")).scalar()
    if last is None:
        return  # an empty database: the seed creates the slots
    last = date.fromisoformat(str(last)[:10])
    place = bind.execute(
        sa.text("SELECT provider_name, location FROM appointment_slots LIMIT 1")
    ).first()
    bind.execute(
        sa.text(
            "DELETE FROM appointment_slots WHERE slot_status = 'available' "
            "AND appointment_date > :today AND NOT EXISTS (SELECT 1 FROM appointments a "
            "WHERE a.slot_id = appointment_slots.slot_id)"
        ),
        {"today": today},
    )
    held = {
        (str(day)[:10], str(start)[:5], service)
        for day, start, service in bind.execute(
            sa.text(
                "SELECT appointment_date, start_time, service FROM appointment_slots "
                "WHERE appointment_date > :today"
            ),
            {"today": today},
        )
    }
    now = datetime.now(UTC)
    new_rows: list[dict] = []
    day = today + timedelta(days=1)
    while day <= last:
        for service, (weekdays, starts) in TIMETABLE.items():
            if day.weekday() not in weekdays:
                continue
            for start in starts:
                if (day.isoformat(), start.strftime("%H:%M"), service) in held:
                    continue  # a visit already holds this care gap's slot at this time
                end = (datetime.combine(day, start) + timedelta(minutes=30)).time()
                new_rows.append(
                    {"slot_id": str(uuid4()), "appointment_date": day, "start_time": start,
                     "end_time": end, "provider_name": place[0], "location": place[1],
                     "service": service, "slot_status": "available", "updated_at": now}
                )
        day += timedelta(days=1)
    if new_rows:
        # A typed table, so dates and times are stored the same way on SQLite and PostgreSQL.
        slots = sa.table(
            "appointment_slots",
            sa.column("slot_id", sa.String),
            sa.column("appointment_date", sa.Date),
            sa.column("start_time", sa.Time),
            sa.column("end_time", sa.Time),
            sa.column("provider_name", sa.String),
            sa.column("location", sa.String),
            sa.column("service", sa.String),
            sa.column("slot_status", sa.String),
            sa.column("updated_at", sa.DateTime(timezone=True)),
        )
        op.bulk_insert(slots, new_rows)

def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM appointment_slots WHERE service <> 'primary_care' "
            "AND slot_status = 'available' AND NOT EXISTS (SELECT 1 FROM appointments a "
            "WHERE a.slot_id = appointment_slots.slot_id)"
        )
    )
    bind.execute(sa.text("UPDATE appointment_slots SET service = 'primary_care'"))
    # Back to one slot per date and time: a free copy goes when a visit (or another free copy)
    # already holds that time.
    bind.execute(
        sa.text(
            "DELETE FROM appointment_slots WHERE slot_status = 'available' "
            "AND NOT EXISTS (SELECT 1 FROM appointments a "
            "WHERE a.slot_id = appointment_slots.slot_id) "
            "AND EXISTS (SELECT 1 FROM appointment_slots o "
            "WHERE o.appointment_date = appointment_slots.appointment_date "
            "AND o.start_time = appointment_slots.start_time "
            "AND o.provider_name = appointment_slots.provider_name "
            "AND o.slot_id <> appointment_slots.slot_id "
            "AND (o.slot_status <> 'available' OR o.slot_id < appointment_slots.slot_id))"
        )
    )
    bind.execute(sa.text("UPDATE care_gap_types SET service = 'primary_care'"))
