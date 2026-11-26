"""patients get a last name and a home hospital

Revision ID: 0009
Revises: 0008

Screens now show the patient's full name, and the worklist shows their hospital. Both columns
are added with an empty default. Existing synthetic patients (MRN-000001 ...) get the same
values a fresh seed gives them: a last name and hospital picked from the MRN number with the
formula in app/domains/diabetes_care_gaps/seed/synthetic_patients.py (copied here so this
migration never changes when that file does). Patients without a numbered MRN stay empty.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREFIX = "MRN-"
LAST_NAMES = (
    "Smith", "Garcia", "Johnson", "Dsouza", "Lee", "Martinez", "Brown", "Patel",
    "Nguyen", "Rodriguez", "Wilson", "Lopez", "Kim", "Hernandez", "Thomas", "Sharma",
)  # fmt: skip
HOSPITALS = (
    "Riverside General Hospital",
    "Northside Medical Center",
    "St. Mary's Hospital",
    "Lakeview Community Hospital",
)


def upgrade() -> None:
    with op.batch_alter_table("patients") as batch:
        batch.add_column(
            sa.Column("last_name", sa.String(100), nullable=False, server_default="")
        )
        batch.add_column(sa.Column("hospital", sa.String(200), nullable=False, server_default=""))
    connection = op.get_bind()
    for (patient_id,) in connection.execute(sa.text("SELECT patient_id FROM patients")).all():
        suffix = patient_id.removeprefix(PREFIX)
        if not (patient_id.startswith(PREFIX) and suffix.isdigit()):
            continue
        number = int(suffix)
        connection.execute(
            sa.text(
                "UPDATE patients SET last_name = :last_name, hospital = :hospital "
                "WHERE patient_id = :patient_id"
            ),
            {
                "last_name": LAST_NAMES[(number * 7) % len(LAST_NAMES)],
                "hospital": HOSPITALS[(number * 3) % len(HOSPITALS)],
                "patient_id": patient_id,
            },
        )


def downgrade() -> None:
    with op.batch_alter_table("patients") as batch:
        batch.drop_column("hospital")
        batch.drop_column("last_name")
