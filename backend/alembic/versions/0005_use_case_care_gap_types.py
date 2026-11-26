"""keep only the four care gaps the use case names, in its words

Revision ID: 0005
Revises: 0004

Renames the four labels. For Foot, BP and Stat: patient care gaps that no call outcome or
appointment points at are removed; a type that is still used anywhere is switched off
(is_active = false) instead of deleted, so no foreign key breaks. Synthetic data only.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_LABELS = {
    "A1c": "HbA1c test",
    "Eye": "Retinal examination",
    "KED": "Kidney screening",
    "PCP": "Primary-care follow-up",
}
OLD_LABELS = {
    "A1c": "HbA1c test",
    "Eye": "Retinal exam",
    "KED": "Kidney health evaluation",
    "PCP": "Primary care follow-up",
}
REMOVED_TYPES = {"Foot": "Foot exam", "BP": "Blood pressure control", "Stat": "Statin therapy"}

GAP_IS_REFERENCED = (
    "EXISTS (SELECT 1 FROM call_outcomes o WHERE o.care_gap_id = patient_care_gaps.care_gap_id) "
    "OR EXISTS (SELECT 1 FROM appointments a WHERE a.care_gap_id = patient_care_gaps.care_gap_id)"
)


def _set_labels(connection: sa.Connection, labels: dict[str, str]) -> None:
    for code, label in labels.items():
        connection.execute(
            sa.text("UPDATE care_gap_types SET label = :label WHERE care_gap_code = :code"),
            {"label": label, "code": code},
        )


def _type_still_used(connection: sa.Connection, code: str) -> bool:
    in_gaps = connection.execute(
        sa.text("SELECT COUNT(*) FROM patient_care_gaps WHERE care_gap_code = :code"),
        {"code": code},
    ).scalar_one()
    in_campaigns = connection.execute(
        sa.text("SELECT COUNT(*) FROM campaign_care_gaps WHERE care_gap_code = :code"),
        {"code": code},
    ).scalar_one()
    return in_gaps + in_campaigns > 0


def _remove_type(connection: sa.Connection, code: str) -> None:
    connection.execute(
        sa.text(
            "DELETE FROM patient_care_gaps "
            f"WHERE care_gap_code = :code AND NOT ({GAP_IS_REFERENCED})"
        ),
        {"code": code},
    )
    if _type_still_used(connection, code):
        connection.execute(
            sa.text("UPDATE care_gap_types SET is_active = :off WHERE care_gap_code = :code"),
            {"off": False, "code": code},
        )
        return
    connection.execute(
        sa.text("DELETE FROM care_gap_types WHERE care_gap_code = :code"), {"code": code}
    )


def upgrade() -> None:
    connection = op.get_bind()
    _set_labels(connection, NEW_LABELS)
    for code in REMOVED_TYPES:
        _remove_type(connection, code)


def downgrade() -> None:
    # Brings the types and labels back. Removed patient care gaps are not recreated.
    connection = op.get_bind()
    _set_labels(connection, OLD_LABELS)
    for code, label in REMOVED_TYPES.items():
        exists = connection.execute(
            sa.text("SELECT COUNT(*) FROM care_gap_types WHERE care_gap_code = :code"),
            {"code": code},
        ).scalar_one()
        if exists:
            connection.execute(
                sa.text("UPDATE care_gap_types SET is_active = :on WHERE care_gap_code = :code"),
                {"on": True, "code": code},
            )
            continue
        connection.execute(
            sa.text(
                "INSERT INTO care_gap_types (care_gap_code, label, is_active, updated_at) "
                "VALUES (:code, :label, :on, CURRENT_TIMESTAMP)"
            ),
            {"code": code, "label": label, "on": True},
        )
