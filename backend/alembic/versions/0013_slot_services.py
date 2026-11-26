"""slots and care-gap types say which service they are for

Revision ID: 0013
Revises: 0012

appointment_slots.service: the kind of visit the slot offers (eye_clinic or primary_care), so
an eye exam is only booked at the eye clinic and a lab test only at primary care.
care_gap_types.service: the service whose slots close that care gap.

Existing rows are filled in with the diabetes pack's values (copied here so this migration never
changes when the pack does): slots at a location with "Eye" in its name are eye_clinic, every
other slot primary_care; the Eye gap needs eye_clinic, every other gap primary_care. Both columns
are then required.

Appointments already booked into the wrong clinic are left as they are: they are history.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("appointment_slots") as batch:
        batch.add_column(sa.Column("service", sa.String(40), nullable=True))
    with op.batch_alter_table("care_gap_types") as batch:
        batch.add_column(sa.Column("service", sa.String(40), nullable=True))

    connection = op.get_bind()
    connection.execute(
        sa.text(
            "UPDATE appointment_slots SET service = CASE "
            "WHEN lower(location) LIKE '%eye%' THEN 'eye_clinic' ELSE 'primary_care' END"
        )
    )
    connection.execute(
        sa.text(
            "UPDATE care_gap_types SET service = CASE "
            "WHEN care_gap_code = 'Eye' THEN 'eye_clinic' ELSE 'primary_care' END"
        )
    )

    with op.batch_alter_table("appointment_slots") as batch:
        batch.alter_column("service", existing_type=sa.String(40), nullable=False)
        batch.create_index("ix_appointment_slots_service", ["service"], unique=False)
    with op.batch_alter_table("care_gap_types") as batch:
        batch.alter_column("service", existing_type=sa.String(40), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("care_gap_types") as batch:
        batch.drop_column("service")
    with op.batch_alter_table("appointment_slots") as batch:
        batch.drop_index("ix_appointment_slots_service")
        batch.drop_column("service")
