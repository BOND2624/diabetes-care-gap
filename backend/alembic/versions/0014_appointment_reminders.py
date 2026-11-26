"""appointments record the day-before reminder

Revision ID: 0014
Revises: 0013

appointments.reminder_sent_at and appointments.reminder_channel (sms or voice), both empty until
the reminder goes out. Existing appointments start without one: a booked visit still in the
future gets its reminder the day before, as new ones do.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("appointments") as batch:
        batch.add_column(sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("reminder_channel", sa.String(10), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("appointments") as batch:
        batch.drop_column("reminder_channel")
        batch.drop_column("reminder_sent_at")
