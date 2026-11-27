"""remove voice consent

Revision ID: 0023
Revises: 0022

The use case is voice only: the agent calls the patients it is given, so there is no separate
voice consent. patients.voice_consent goes. A patient who says "stop calling me" is now closed in
their campaigns instead.

Members excluded only for "no_voice_consent" were never contacted; that reason no longer exists, so
those rows go (the patient is simply not in the campaign and can be added like anyone else).

The downgrade puts the column back with everyone consenting; removed exclusions are not restored.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "DELETE FROM campaign_members WHERE eligibility_status = 'excluded' "
            "AND member_status = 'no_voice_consent' "
            "AND NOT EXISTS (SELECT 1 FROM outreach_attempts a "
            "WHERE a.campaign_member_id = campaign_members.campaign_member_id) "
            "AND NOT EXISTS (SELECT 1 FROM worklist_items w "
            "WHERE w.campaign_member_id = campaign_members.campaign_member_id) "
            "AND NOT EXISTS (SELECT 1 FROM appointments p "
            "WHERE p.campaign_member_id = campaign_members.campaign_member_id)"
        )
    )
    with op.batch_alter_table("patients") as batch:
        batch.drop_column("voice_consent")


def downgrade() -> None:
    with op.batch_alter_table("patients") as batch:
        batch.add_column(
            sa.Column("voice_consent", sa.Boolean(), nullable=False, server_default=sa.true())
        )
