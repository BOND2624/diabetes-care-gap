"""Automated campaigns: a campaign's mode, and each patient's simulated scenario.

  campaigns.mode                 normal (calls as before) or automated (the agent talks to a
                                 simulated patient, played by a chat model, at each planned time)
  campaign_members.scenario      in an automated campaign: what the simulated patient does on
                                 the call (books, asks for a callback, doesn't answer, ...)

Revision ID: 0026
Revises: 0025
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MODE = sa.Enum(
    "normal",
    "automated",
    native_enum=False,
    create_constraint=True,
    length=40,
    name="ck_campaignmode",
)


def upgrade() -> None:
    with op.batch_alter_table("campaigns") as batch:
        batch.add_column(sa.Column("mode", MODE, nullable=False, server_default="normal"))
    with op.batch_alter_table("campaign_members") as batch:
        batch.add_column(sa.Column("scenario", sa.String(40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("campaign_members") as batch:
        batch.drop_column("scenario")
    # The CHECK goes first: SQLite rebuilds the table and would keep a CHECK on a gone column.
    with op.batch_alter_table("campaigns") as batch:
        batch.drop_constraint("ck_campaignmode", type_="check")
        batch.drop_column("mode")
