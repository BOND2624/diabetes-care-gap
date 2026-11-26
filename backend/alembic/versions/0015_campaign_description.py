"""campaigns get a description

Revision ID: 0015
Revises: 0014

campaigns.description: what the campaign is for, written on the New campaign form. Optional;
existing campaigns start with an empty one.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("campaigns") as batch:
        batch.add_column(
            sa.Column("description", sa.String(1000), nullable=False, server_default="")
        )


def downgrade() -> None:
    with op.batch_alter_table("campaigns") as batch:
        batch.drop_column("description")
