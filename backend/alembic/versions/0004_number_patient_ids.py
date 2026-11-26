"""renumber patient ids to the PT-001 format

Revision ID: 0004
Revises: 0003

Seeded ids keep their number (PT-000007 becomes PT-007). Ids that are not numbered
(PT-89d8425d893e) get the next numbers, oldest first. Each patient row is copied under its
new id, its care gaps and campaign memberships are moved across, and the old row is removed,
so foreign keys stay valid on PostgreSQL as well as SQLite.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREFIX = "PT-"
TABLES_THAT_POINT_AT_PATIENTS = ("patient_care_gaps", "campaign_members")


def _number(patient_id: str) -> int | None:
    suffix = patient_id.removeprefix(PREFIX)
    return int(suffix) if suffix.isdigit() else None


def _new_ids(rows: list[tuple[str, object]], width: int) -> dict[str, str]:
    numbered = {patient_id: _number(patient_id) for patient_id, _ in rows}
    highest = max((number for number in numbered.values() if number is not None), default=0)
    renames: dict[str, str] = {}
    for patient_id, number in numbered.items():
        if number is not None:
            renames[patient_id] = f"{PREFIX}{number:0{width}d}"
    unnumbered = [row for row in rows if numbered[row[0]] is None]
    for patient_id, _ in sorted(unnumbered, key=lambda row: str(row[1])):
        highest += 1
        renames[patient_id] = f"{PREFIX}{highest:0{width}d}"
    return {old: new for old, new in renames.items() if old != new}


def _move_patient(connection: sa.Connection, columns: list[str], old: str, new: str) -> None:
    other_columns = [column for column in columns if column != "patient_id"]
    column_list = ", ".join(other_columns)
    connection.execute(
        sa.text(
            f"INSERT INTO patients (patient_id, {column_list}) "
            f"SELECT :new, {column_list} FROM patients WHERE patient_id = :old"
        ),
        {"new": new, "old": old},
    )
    for table in TABLES_THAT_POINT_AT_PATIENTS:
        connection.execute(
            sa.text(f"UPDATE {table} SET patient_id = :new WHERE patient_id = :old"),
            {"new": new, "old": old},
        )
    connection.execute(sa.text("DELETE FROM patients WHERE patient_id = :old"), {"old": old})


def _renumber(width: int) -> None:
    connection = op.get_bind()
    columns = [column["name"] for column in sa.inspect(connection).get_columns("patients")]
    rows = connection.execute(sa.text("SELECT patient_id, updated_at FROM patients")).all()
    renames = _new_ids([(row[0], row[1]) for row in rows], width)
    existing = {row[0] for row in rows}
    clashes = set(renames.values()) & (existing - set(renames))
    if clashes:
        raise RuntimeError(f"New patient ids already in use: {sorted(clashes)}")
    for old, new in renames.items():
        _move_patient(connection, columns, old, new)


def upgrade() -> None:
    _renumber(width=3)


def downgrade() -> None:
    # Back to six digits. Ids that were random before the upgrade stay numbered.
    _renumber(width=6)
