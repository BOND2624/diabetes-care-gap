"""Two outcome codes for new call scenarios.

  IDENTITY_DECLINED    the caller would not give a date of birth (not a failed check: no lock)
  ABUSIVE_CALL_ENDED   the call ended after abusive language; a person decides on any further call

Revision ID: 0023
Revises: 0022
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_CODES = [
    ("IDENTITY_DECLINED", "outcome", "Caller would not confirm identity"),
    ("ABUSIVE_CALL_ENDED", "outcome", "Call ended after abusive language"),
]


def upgrade() -> None:
    codes = sa.table(
        "call_outcome_codes",
        sa.column("outcome_code", sa.String),
        sa.column("category", sa.String),
        sa.column("label", sa.String),
        sa.column("is_active", sa.Boolean),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    bind = op.get_bind()
    # An empty table is a new database: the seed adds every code, these included.
    if bind.execute(sa.select(codes.c.outcome_code).limit(1)).first() is None:
        return
    existing = set(bind.execute(sa.select(codes.c.outcome_code)).scalars())
    rows = [
        {"outcome_code": code, "category": category, "label": label, "is_active": True,
         "updated_at": datetime.now(UTC)}
        for code, category, label in NEW_CODES
        if code not in existing
    ]
    if rows:
        op.bulk_insert(codes, rows)


def downgrade() -> None:
    op.execute(
        "DELETE FROM call_outcome_codes WHERE outcome_code IN ('IDENTITY_DECLINED', 'ABUSIVE_CALL_ENDED') "
        "AND outcome_code NOT IN (SELECT outcome_code FROM call_outcomes)"
    )
