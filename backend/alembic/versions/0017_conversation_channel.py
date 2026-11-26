"""conversations record their channel and agent engine; record-review escalation code

Revision ID: 0017
Revises: 0016

The Chat screen talks to the same agent the calls use, so a conversation can now come from a
chat as well as a phone call:
  conversations.channel       "voice" (a call; every existing row) or "chat"
  conversations.agent_engine  which conversation engine answered: "scripted" (approved-script
                              orchestrator) or "realtime" (the LLM voice agent). Empty on old rows.
One outcome code is added, ESCALATE_RECORD_REVIEW: the realtime agent checks its own record at
the end of every call and hands any contradiction to a person.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_CODE = ("ESCALATE_RECORD_REVIEW", "escalation", "Call record needs review")


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(
            sa.Column("channel", sa.String(20), nullable=False, server_default="voice")
        )
        batch.add_column(sa.Column("agent_engine", sa.String(20), nullable=True))
    codes = sa.table(
        "call_outcome_codes",
        sa.column("outcome_code", sa.String),
        sa.column("category", sa.String),
        sa.column("label", sa.String),
        sa.column("is_active", sa.Boolean),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    bind = op.get_bind()
    seeded = bind.execute(sa.select(codes.c.outcome_code).limit(1)).first() is not None
    exists = bind.execute(
        sa.select(codes.c.outcome_code).where(codes.c.outcome_code == NEW_CODE[0])
    ).first()
    # An empty table is a new database: the seed adds every code, this one included.
    if seeded and exists is None:
        op.bulk_insert(
            codes,
            [{"outcome_code": NEW_CODE[0], "category": NEW_CODE[1], "label": NEW_CODE[2],
              "is_active": True, "updated_at": datetime.now(UTC)}],
        )


def downgrade() -> None:
    op.execute(
        "DELETE FROM call_outcome_codes WHERE outcome_code = 'ESCALATE_RECORD_REVIEW' "
        "AND outcome_code NOT IN (SELECT outcome_code FROM call_outcomes)"
    )
    with op.batch_alter_table("conversations") as batch:
        batch.drop_column("agent_engine")
        batch.drop_column("channel")
