"""patient numbers become MRNs

Revision ID: 0008
Revises: 0007

The patient number shown everywhere is now an MRN (medical record number) in the form
MRN-000001, replacing PT-001. It stays in patients.patient_id, the key other tables use, so no
column changes: each patient row is copied under its MRN, its care gaps and campaign
memberships are moved across, and the old row is removed, so foreign keys stay valid on
PostgreSQL as well as SQLite. Numbers are kept: PT-007 becomes MRN-000007. Ids that are not
numbered PT- ids are left alone. Downgrade turns MRN-000007 back into PT-007.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_PREFIX, OLD_DIGITS = "PT-", 3
NEW_PREFIX, NEW_DIGITS = "MRN-", 6
TABLES_THAT_POINT_AT_PATIENTS = ("patient_care_gaps", "campaign_members")


def _renames(ids: list[str], source: str, target: str, digits: int) -> dict[str, str]:
    renames = {}
    for patient_id in ids:
        suffix = patient_id.removeprefix(source)
        if patient_id.startswith(source) and suffix.isdigit():
            renames[patient_id] = f"{target}{int(suffix):0{digits}d}"
    return renames


def _move(source: str, target: str, digits: int) -> None:
    connection = op.get_bind()
    columns = [column["name"] for column in sa.inspect(connection).get_columns("patients")]
    other_columns = ", ".join(column for column in columns if column != "patient_id")
    ids = [row[0] for row in connection.execute(sa.text("SELECT patient_id FROM patients"))]
    renames = _renames(ids, source, target, digits)
    clashes = set(renames.values()) & (set(ids) - set(renames))
    if clashes:
        raise RuntimeError(f"Patient numbers already in use: {sorted(clashes)[:10]}")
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
    _move(OLD_PREFIX, NEW_PREFIX, NEW_DIGITS)


def downgrade() -> None:
    _move(NEW_PREFIX, OLD_PREFIX, OLD_DIGITS)
