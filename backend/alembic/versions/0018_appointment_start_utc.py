"""appointment start times stored as UTC, matching their slots

Revision ID: 0018
Revises: 0017

Data only, no schema change. Appointment start times were written as clinic local time while
every other time in the database is UTC. SQLite drops the offset, so on a server that is not on
UTC the visit time was read back hours off (reminders and the nightly closure compared it with
UTC times). Each active or past appointment's start is recomputed from its slot, which is the
source of truth for when the visit is: the slot's date and start time on the server's clock.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time

import sqlalchemy as sa

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _as_date(value: object) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _as_time(value: object) -> time:
    return value if isinstance(value, time) else time.fromisoformat(str(value)[:8])


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT a.appointment_id, s.appointment_date, s.start_time "
            "FROM appointments a JOIN appointment_slots s ON s.slot_id = a.slot_id"
        )
    ).all()
    appointments = sa.table(
        "appointments",
        sa.column("appointment_id", sa.String),
        sa.column("appointment_start", sa.DateTime(timezone=True)),
    )
    for appointment_id, day, start in rows:
        starts = datetime.combine(_as_date(day), _as_time(start)).astimezone().astimezone(UTC)
        bind.execute(
            appointments.update()
            .where(appointments.c.appointment_id == appointment_id)
            .values(appointment_start=starts)
        )


def downgrade() -> None:
    # The UTC values are correct on every database; nothing to undo.
    pass
