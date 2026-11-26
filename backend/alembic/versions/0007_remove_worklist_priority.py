"""remove worklist priority

Revision ID: 0007
Revises: 0006

The agent no longer ranks work for people: worklist items carry no priority, and outcome
codes no longer suggest one. Staff decide what to do first. Drops worklist_items.priority
(with its index and CHECK) and call_outcome_codes.default_priority. Downgrade restores the
columns with every item at P2 and no code default, because the dropped values are gone.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIORITY_VALUES = ("P0", "P1", "P2", "P3")


def _priority_type() -> sa.Enum:
    return sa.Enum(
        *PRIORITY_VALUES, name="ck_priority", native_enum=False, create_constraint=True, length=40
    )


def upgrade() -> None:
    # The CHECK goes first: SQLite rebuilds the table and would keep a CHECK on a gone column.
    with op.batch_alter_table("worklist_items") as batch:
        batch.drop_index(op.f("ix_worklist_items_priority"))
        batch.drop_constraint("ck_priority", type_="check")
        batch.drop_column("priority")
    with op.batch_alter_table("call_outcome_codes") as batch:
        batch.drop_constraint("ck_priority", type_="check")
        batch.drop_column("default_priority")


def downgrade() -> None:
    with op.batch_alter_table("call_outcome_codes") as batch:
        batch.add_column(sa.Column("default_priority", _priority_type(), nullable=True))
    with op.batch_alter_table("worklist_items") as batch:
        batch.add_column(
            sa.Column("priority", _priority_type(), nullable=False, server_default="P2")
        )
    op.create_index(
        op.f("ix_worklist_items_priority"), "worklist_items", ["priority"], unique=False
    )
