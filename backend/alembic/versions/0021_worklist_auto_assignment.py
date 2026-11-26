"""worklist items are assigned automatically, by the kind of concern

Revision ID: 0021
Revises: 0020

Every new worklist item is now given to a person by the system, from the concern it is about
(transport or scheduling, cost, a clinical question, an emergency, a callback...). New columns:
  worklist_items.assigned_role      the role the rule chose (e.g. staff_coordinator)
  worklist_items.assignment_source  "automatic" (the rule) or "manual" (a coordinator changed it)
  worklist_items.assigned_at        when it was last assigned
worklist_items.claimed_by keeps holding WHO it is assigned to (migration 0016).

The status follows the work: unassigned (no active person in that role) -> assigned ->
in_progress -> resolved. Existing open items become "assigned" when someone holds them and
"unassigned" otherwise; "open" stays allowed for old rows.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = ("open", "claimed", "resolved")
NEW_STATUSES = ("open", "claimed", "resolved", "unassigned", "assigned", "in_progress")


def _status_type(values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(
        *values, native_enum=False, create_constraint=True, length=40, name="ck_workliststatus"
    )


def upgrade() -> None:
    # Batch mode, because SQLite can change a CHECK only by rebuilding the table.
    with op.batch_alter_table("worklist_items") as batch:
        batch.add_column(sa.Column("assigned_role", sa.String(40), nullable=True))
        batch.add_column(sa.Column("assignment_source", sa.String(20), nullable=True))
        batch.add_column(sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True))
        batch.alter_column(
            "status",
            existing_type=_status_type(OLD_STATUSES),
            type_=_status_type(NEW_STATUSES),
            existing_nullable=False,
        )
    op.execute(
        "UPDATE worklist_items SET status = 'assigned', assignment_source = 'manual', "
        "assigned_at = updated_at WHERE status = 'open' AND claimed_by IS NOT NULL"
    )
    op.execute(
        "UPDATE worklist_items SET status = 'unassigned', assigned_role = 'staff_coordinator' "
        "WHERE status = 'open' AND claimed_by IS NULL"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE worklist_items SET status = 'open' "
        "WHERE status IN ('unassigned', 'assigned', 'in_progress')"
    )
    with op.batch_alter_table("worklist_items") as batch:
        batch.alter_column(
            "status",
            existing_type=_status_type(NEW_STATUSES),
            type_=_status_type(OLD_STATUSES),
            existing_nullable=False,
        )
        batch.drop_column("assigned_at")
        batch.drop_column("assignment_source")
        batch.drop_column("assigned_role")
