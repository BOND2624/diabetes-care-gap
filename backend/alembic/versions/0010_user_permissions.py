"""per-user permissions

Revision ID: 0010
Revises: 0009

Adds app_users.permissions: the JSON list of permission keys an Admin chose for this user on
the Role Permissions screen. Empty (NULL) for everyone, which means "the defaults of your
role", so nobody's access changes with this migration.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("app_users") as batch:
        batch.add_column(sa.Column("permissions", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("app_users") as batch:
        batch.drop_column("permissions")
