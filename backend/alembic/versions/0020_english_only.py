"""English only: every patient's language is English

Revision ID: 0020
Revises: 0019

Data only, no schema change. The agent, reminders and screens are English only, so every patient
is recorded as English (the seed used to make a quarter of them Spanish, and the voice agent then
spoke Spanish to them). The demo worklist reason that asked for a Spanish call is reworded. The
downgrade cannot know who was Spanish before; it changes nothing.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text("UPDATE patients SET preferred_language = 'en' WHERE preferred_language <> 'en'")
    )
    bind.execute(
        sa.text(
            "UPDATE worklist_items SET reason = 'Prefers a call after lunch' "
            "WHERE reason = 'Prefers a call in Spanish'"
        )
    )


def downgrade() -> None:
    pass
