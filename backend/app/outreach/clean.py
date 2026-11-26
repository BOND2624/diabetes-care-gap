"""Clears everything campaigns produced, keeping patients, slots, users and settings.

`python -m app.outreach.seed --clean` uses it. Removed: campaigns (with their care gaps and
members), every call (outreach attempts, conversations, transcript turns, coded outcomes), the
worklist, and appointments, which belong to a campaign member and so cannot outlive the campaign.
Kept: users, settings, patients and their care gaps, appointment slots, the lookup tables and the
audit log. What the removed rows had changed is put back: every slot is free again and every
care gap is open again, as the seed loads them. One transaction: all of it or nothing.
"""

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import utc_now
from app.outreach.enums import CareGapStatus, SlotStatus
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CallOutcome,
    Campaign,
    CampaignCareGap,
    CampaignMember,
    Conversation,
    ConversationTurn,
    OutreachAttempt,
    PatientCareGap,
    WorklistItem,
)

# Children before parents, so no foreign key is ever left pointing at a removed row.
REMOVED = (
    ("conversation_turns", ConversationTurn),
    ("call_outcomes", CallOutcome),
    ("appointments", Appointment),
    ("worklist_items", WorklistItem),
    ("conversations", Conversation),
    ("outreach_attempts", OutreachAttempt),
    ("campaign_members", CampaignMember),
    ("campaign_care_gaps", CampaignCareGap),
    ("campaigns", Campaign),
)


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def clean_campaign_data(db: Session, actor_id: str | None = None) -> dict[str, int]:
    """Removes the campaign data and returns how many rows of each kind went (plus the slots
    freed and care gaps reopened). The caller commits."""
    counts = {name: _count(db, model) for name, model in REMOVED}
    for _, model in REMOVED:
        db.execute(delete(model))
    counts["slots_freed"] = db.execute(
        update(AppointmentSlot)
        .where(AppointmentSlot.slot_status != SlotStatus.AVAILABLE)
        .values(slot_status=SlotStatus.AVAILABLE, updated_by=actor_id, updated_at=utc_now())
    ).rowcount
    counts["care_gaps_reopened"] = db.execute(
        update(PatientCareGap)
        .where(PatientCareGap.status != CareGapStatus.OPEN)
        .values(status=CareGapStatus.OPEN, updated_by=actor_id, updated_at=utc_now())
    ).rowcount
    log_audit(
        db,
        actor_id,
        "seed.clean",
        "system",
        "campaign_data",
        ", ".join(f"{name}: {count}" for name, count in counts.items()),
    )
    return counts
