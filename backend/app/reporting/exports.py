"""CSV exports for reporting. Read-only, and the same filters as the dashboard.

One row per call attempt. Patients appear only by their id: no name, phone or birth date,
so the file is safe to share inside the team.
"""

import csv
import io
from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import as_utc
from app.outreach.enums import OutcomeCategory
from app.outreach.models import (
    CallOutcome,
    CallOutcomeCode,
    Campaign,
    CampaignMember,
    Conversation,
    OutreachAttempt,
    Patient,
)
from app.reporting.dashboard import DashboardScope, _calls

CALL_COLUMNS = (
    "dialed_at_utc",
    "campaign",
    "patient_id",
    "language",
    "call_result",
    "outcome_status",
    "identity_verified",
    "primary_outcome",
    "barriers",
    "escalations",
)
LIST_SEPARATOR = "; "
# Spreadsheet apps run a cell starting with these as a formula; a leading ' keeps it text.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: object) -> str:
    text = "" if value is None else str(getattr(value, "value", value))
    return f"'{text}" if text.startswith(FORMULA_STARTS) else text


def _outcomes_by_attempt(db: Session, attempt_ids: list[str]) -> dict[str, dict[str, list[str]]]:
    found: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    if not attempt_ids:
        return found
    rows = db.execute(
        select(
            CallOutcome.attempt_id,
            CallOutcome.is_primary,
            CallOutcomeCode.category,
            CallOutcomeCode.label,
        )
        .join(CallOutcomeCode, CallOutcomeCode.outcome_code == CallOutcome.outcome_code)
        .where(CallOutcome.attempt_id.in_(attempt_ids))
        .order_by(CallOutcomeCode.label)
    ).all()
    for attempt_id, is_primary, category, label in rows:
        if is_primary:
            found[attempt_id]["primary"].append(label)
        if category is OutcomeCategory.BARRIER:
            found[attempt_id]["barriers"].append(label)
        if category is OutcomeCategory.ESCALATION:
            found[attempt_id]["escalations"].append(label)
    return found


def call_rows(db: Session, scope: DashboardScope) -> Iterable[tuple[object, ...]]:
    query = _calls(
        select(
            OutreachAttempt.attempt_id,
            OutreachAttempt.dialed_at,
            Campaign.campaign_name,
            Patient.patient_id,
            Patient.preferred_language,
            OutreachAttempt.call_result,
            OutreachAttempt.outcome_status,
            Conversation.verification_passed_at,
        )
        .select_from(OutreachAttempt)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
        .join(Campaign, Campaign.campaign_id == CampaignMember.campaign_id)
        .join(Patient, Patient.patient_id == CampaignMember.patient_id)
        .outerjoin(Conversation, Conversation.attempt_id == OutreachAttempt.attempt_id)
        .order_by(OutreachAttempt.dialed_at, OutreachAttempt.attempt_id),
        scope,
    )
    attempts = db.execute(query).all()
    outcomes = _outcomes_by_attempt(db, [row.attempt_id for row in attempts])
    for row in attempts:
        found = outcomes.get(row.attempt_id, {})
        yield (
            as_utc(row.dialed_at).isoformat(timespec="seconds"),
            row.campaign_name,
            row.patient_id,
            row.preferred_language,
            row.call_result,
            row.outcome_status,
            "yes" if row.verification_passed_at is not None else "no",
            LIST_SEPARATOR.join(found.get("primary", [])),
            LIST_SEPARATOR.join(found.get("barriers", [])),
            LIST_SEPARATOR.join(found.get("escalations", [])),
        )


def calls_csv(db: Session, scope: DashboardScope) -> tuple[str, int]:
    """The CSV text and how many calls it holds."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CALL_COLUMNS)
    count = 0
    for row in call_rows(db, scope):
        writer.writerow([_cell(value) for value in row])
        count += 1
    return buffer.getvalue(), count
