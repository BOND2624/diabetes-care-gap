"""shorter MRNs: MRN-000001 becomes MRN-001

Revision ID: 0011
Revises: 0010

Same number, three digits (numbers past 999 simply get longer). Each patient row is copied
under its new MRN, its care gaps and campaign memberships are moved across, and the old row is
removed, so foreign keys stay valid on PostgreSQL as well as SQLite. Downgrade pads back to six.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREFIX = "MRN-"
TABLES_THAT_POINT_AT_PATIENTS = ("patient_care_gaps", "campaign_members")


def _renumber(digits: int) -> None:
    connection = op.get_bind()
    columns = [column["name"] for column in sa.inspect(connection).get_columns("patients")]
    other_columns = ", ".join(column for column in columns if column != "patient_id")
    ids = [row[0] for row in connection.execute(sa.text("SELECT patient_id FROM patients"))]
    renames = {}
    for patient_id in ids:
        suffix = patient_id.removeprefix(PREFIX)
        if patient_id.startswith(PREFIX) and suffix.isdigit():
            new = f"{PREFIX}{int(suffix):0{digits}d}"
            if new != patient_id:
                renames[patient_id] = new
    clashes = set(renames.values()) & (set(ids) - set(renames))
    if clashes:
        raise RuntimeError(f"MRNs already in use: {sorted(clashes)[:10]}")
    for old, new in renames.items():
        connection.execute(
            sa.text(
                f"INSERT INTO patients (patient_id, {other_columns}) "
                f"SELECT :new, {other_columns} FROM patients WHERE patient_id = :old"
            ),
            {"new": new, "old": old},
        )
        for table in TABLES_THAT_POINT_AT_PATIENTS:
            connection.execute(
                sa.text(f"UPDATE {table} SET patient_id = :new WHERE patient_id = :old"),
                {"new": new, "old": old},
            )
        connection.execute(sa.text("DELETE FROM patients WHERE patient_id = :old"), {"old": old})


def upgrade() -> None:
    _renumber(digits=3)


def downgrade() -> None:
    _renumber(digits=6)
