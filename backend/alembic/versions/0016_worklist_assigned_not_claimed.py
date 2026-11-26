"""worklist items are assigned, not claimed

Revision ID: 0016
Revises: 0015

Claiming is gone: a coordinator or the Admin assigns each item, and worklist_items.claimed_by now
holds who it is assigned to. Items that were "claimed" are simply open and assigned to the same
person; nothing else changes.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE worklist_items SET status = 'open' WHERE status = 'claimed'")


def downgrade() -> None:
    op.execute(
        "UPDATE worklist_items SET status = 'claimed' "
        "WHERE status = 'open' AND claimed_by IS NOT NULL"
    )
