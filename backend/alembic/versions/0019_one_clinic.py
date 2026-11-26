"""one clinic for now: every visit is booked at Northside Primary Care

Revision ID: 0019
Revises: 0018

Data only, no schema change. The slots named two clinics (Riverside Eye Clinic for eye exams,
Northside Primary Care for everything else) and the voice agent's settings named a third. For now
there is one clinic, Northside Primary Care, 45 Oak Avenue (Dr. Chen), and it offers every visit:
  care_gap_types     every care gap is closed by the primary_care service
  appointment_slots  free slots at any other clinic are removed (no visit was ever booked into
                     them); slots that hold or held a visit are kept, so no appointment loses its
                     slot, and are moved to Northside Primary Care with the same date and time.
                     Every slot then carries the same clinic name, address and provider.
The downgrade cannot bring back the removed free slots; it only points the eye exam back at the
eye_clinic service.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SERVICE = "primary_care"
LOCATION = "Northside Primary Care, 45 Oak Avenue"
PROVIDER = "Dr. Chen"


def upgrade() -> None:
    bind = op.get_bind()
    params = {"service": SERVICE, "location": LOCATION, "provider": PROVIDER}
    bind.execute(
        sa.text("UPDATE care_gap_types SET service = :service WHERE service <> :service"), params
    )
    bind.execute(
        sa.text(
            "DELETE FROM appointment_slots "
            "WHERE (service <> :service OR location NOT LIKE 'Northside Primary Care%') "
            "AND slot_status <> 'booked' "
            "AND NOT EXISTS (SELECT 1 FROM appointments a "
            "WHERE a.slot_id = appointment_slots.slot_id)"
        ),
        params,
    )
    bind.execute(
        sa.text(
            "UPDATE appointment_slots SET service = :service, location = :location, "
            "provider_name = :provider "
            "WHERE service <> :service OR location <> :location OR provider_name <> :provider"
        ),
        params,
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text("UPDATE care_gap_types SET service = 'eye_clinic' WHERE care_gap_code = 'Eye'")
    )
