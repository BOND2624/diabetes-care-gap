"""one conversation per outreach attempt; unique transcript order

Revision ID: 0006
Revises: 0005

The database design links outreach_attempts 1 -- 1 conversations ("one row per connected
call"), and transcript lines are read back in sequence_number order. Both rules were only
implied; this makes the database enforce them. If existing rows already break a rule, the
upgrade stops and names the offending ids instead of deleting anything.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DUPLICATE_CONVERSATIONS = (
    "SELECT attempt_id FROM conversations GROUP BY attempt_id HAVING COUNT(*) > 1"
)
DUPLICATE_TURNS = (
    "SELECT conversation_id FROM conversation_turns "
    "GROUP BY conversation_id, sequence_number HAVING COUNT(*) > 1"
)


def _refuse_if_any(connection: sa.Connection, query: str, what: str) -> None:
    offenders = [row[0] for row in connection.execute(sa.text(query))]
    if offenders:
        raise RuntimeError(f"Cannot add the constraint: {what} for {sorted(set(offenders))[:10]}")


def upgrade() -> None:
    connection = op.get_bind()
    _refuse_if_any(connection, DUPLICATE_CONVERSATIONS, "more than one conversation per attempt")
    _refuse_if_any(connection, DUPLICATE_TURNS, "repeated turn sequence numbers")
    with op.batch_alter_table("conversations") as batch:
        batch.create_unique_constraint("uq_conversations_attempt_id", ["attempt_id"])
    with op.batch_alter_table("conversation_turns") as batch:
        batch.create_unique_constraint(
            "uq_conversation_turns_sequence", ["conversation_id", "sequence_number"]
        )


def downgrade() -> None:
    with op.batch_alter_table("conversation_turns") as batch:
        batch.drop_constraint("uq_conversation_turns_sequence", type_="unique")
    with op.batch_alter_table("conversations") as batch:
        batch.drop_constraint("uq_conversations_attempt_id", type_="unique")
