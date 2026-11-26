"""add the campaign_coordinator role

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_ROLES = ("admin", "staff_coordinator", "staff")
NEW_ROLES = ("admin", "staff_coordinator", "campaign_coordinator", "staff")


def _role_type(roles: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*roles, native_enum=False, create_constraint=True, length=40, name="ck_approle")


def _replace_allowed_roles(old_roles: tuple[str, ...], new_roles: tuple[str, ...]) -> None:
    # Batch mode, because SQLite can change a CHECK only by rebuilding the table.
    with op.batch_alter_table("app_users") as batch:
        batch.alter_column("role", existing_type=_role_type(old_roles), type_=_role_type(new_roles))


def upgrade() -> None:
    _replace_allowed_roles(OLD_ROLES, NEW_ROLES)


def downgrade() -> None:
    op.execute(
        "UPDATE app_users SET role = 'staff_coordinator' WHERE role = 'campaign_coordinator'"
    )
    _replace_allowed_roles(NEW_ROLES, OLD_ROLES)
