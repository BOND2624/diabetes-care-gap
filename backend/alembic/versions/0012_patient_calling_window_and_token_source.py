"""patients get a preferred calling window; conversations say whether tokens were estimated

Revision ID: 0012
Revises: 0011

patients.calling_window_start / calling_window_end (both empty: no preference). A call needs
the campaign's window and the patient's window to be open. Existing synthetic patients
(MRN-001 ...) get the window a fresh seed gives them, from the MRN number with the formula in
app/domains/diabetes_care_gaps/seed/synthetic_patients.py (copied here so this migration never
changes when that file does). Patients without a numbered MRN keep no preference.

conversations.tokens_estimated: true when the token counts are an estimate rather than what
the model provider reported. Every conversation saved before this revision used the old
length-based estimate, so they are all marked estimated.
"""

from collections.abc import Sequence
from datetime import time

import sqlalchemy as sa

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREFIX = "MRN-"
WINDOWS = (
    None,
    (time(9, 0), time(12, 0)),
    (time(12, 0), time(16, 0)),
    (time(16, 0), time(20, 0)),
)


def upgrade() -> None:
    with op.batch_alter_table("patients") as batch:
        batch.add_column(sa.Column("calling_window_start", sa.Time(), nullable=True))
        batch.add_column(sa.Column("calling_window_end", sa.Time(), nullable=True))
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(sa.Column("tokens_estimated", sa.Boolean(), nullable=True))

    connection = op.get_bind()
    # Bound as Time so each database gets the format its Time column expects.
    set_window = sa.text(
        "UPDATE patients SET calling_window_start = :start, calling_window_end = :end "
        "WHERE patient_id = :id"
    ).bindparams(sa.bindparam("start", type_=sa.Time()), sa.bindparam("end", type_=sa.Time()))
    for (patient_id,) in connection.execute(sa.text("SELECT patient_id FROM patients")).all():
        suffix = patient_id.removeprefix(PREFIX)
        if not (patient_id.startswith(PREFIX) and suffix.isdigit()):
            continue
        window = WINDOWS[int(suffix) % len(WINDOWS)]
        if window is None:
            continue
        connection.execute(set_window, {"start": window[0], "end": window[1], "id": patient_id})
    connection.execute(
        sa.text(
            "UPDATE conversations SET tokens_estimated = :estimated "
            "WHERE prompt_tokens IS NOT NULL OR completion_tokens IS NOT NULL"
        ),
        {"estimated": True},
    )


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.drop_column("tokens_estimated")
    with op.batch_alter_table("patients") as batch:
        batch.drop_column("calling_window_end")
        batch.drop_column("calling_window_start")
