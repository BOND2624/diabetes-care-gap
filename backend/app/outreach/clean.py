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
from app.core.errors import ApiError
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


def delete_campaign(db: Session, actor_id: str, campaign_id: str) -> dict[str, int]:
    """The Admin deletes one campaign and everything it produced: its patient list, every call
    (attempts, conversations, transcript turns, coded outcomes), its Worklist items and its
    appointments. The slots those appointments held are free again, and a care gap that was only
    waiting for one of them is open again. Patients, slots, users and the audit log stay. Refused
    while one of its calls is in progress. The caller commits."""
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ApiError(404, "not_found", "Campaign not found")
    members = select(CampaignMember.campaign_member_id).where(
        CampaignMember.campaign_id == campaign_id
    )
    attempts = select(OutreachAttempt.attempt_id).where(
        OutreachAttempt.campaign_member_id.in_(members)
    )
    conversations = select(Conversation.conversation_id).where(
        Conversation.attempt_id.in_(attempts)
    )
    live = db.scalar(
        select(Conversation.conversation_id)
        .where(Conversation.attempt_id.in_(attempts), Conversation.ended_at.is_(None))
        .limit(1)
    )
    if live is not None:
        raise ApiError(409, "call_in_progress", "A call for this campaign is in progress")
    appointments = db.execute(
        select(Appointment.slot_id, Appointment.care_gap_id).where(
            Appointment.campaign_member_id.in_(members)
        )
    ).all()
    slot_ids = [row.slot_id for row in appointments]
    gap_ids = [row.care_gap_id for row in appointments]
    counts = {
        "conversation_turns": db.execute(
            delete(ConversationTurn).where(ConversationTurn.conversation_id.in_(conversations))
        ).rowcount,
        "call_outcomes": db.execute(
            delete(CallOutcome).where(CallOutcome.attempt_id.in_(attempts))
        ).rowcount,
        "appointments": db.execute(
            delete(Appointment).where(Appointment.campaign_member_id.in_(members))
        ).rowcount,
        "worklist_items": db.execute(
            delete(WorklistItem).where(WorklistItem.campaign_member_id.in_(members))
        ).rowcount,
    }
    counts["conversations"] = db.execute(
        delete(Conversation).where(Conversation.attempt_id.in_(attempts))
    ).rowcount
    counts["outreach_attempts"] = db.execute(
        delete(OutreachAttempt).where(OutreachAttempt.campaign_member_id.in_(members))
    ).rowcount
    counts["campaign_members"] = db.execute(
        delete(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
    ).rowcount
    db.execute(delete(CampaignCareGap).where(CampaignCareGap.campaign_id == campaign_id))
    db.execute(delete(Campaign).where(Campaign.campaign_id == campaign_id))
    counts["slots_freed"] = (
        db.execute(
            update(AppointmentSlot)
            .where(
                AppointmentSlot.slot_id.in_(slot_ids),
                AppointmentSlot.slot_status != SlotStatus.AVAILABLE,
            )
            .values(slot_status=SlotStatus.AVAILABLE, updated_by=actor_id, updated_at=utc_now())
        ).rowcount
        if slot_ids
        else 0
    )
    counts["care_gaps_reopened"] = (
        db.execute(
            update(PatientCareGap)
            .where(
                PatientCareGap.care_gap_id.in_(gap_ids),
                PatientCareGap.status == CareGapStatus.APPOINTMENT_PENDING,
            )
            .values(status=CareGapStatus.OPEN, updated_by=actor_id, updated_at=utc_now())
        ).rowcount
        if gap_ids
        else 0
    )
    log_audit(
        db,
        actor_id,
        "campaign.delete",
        "campaign",
        campaign_id,
        f"{campaign.campaign_name}: "
        + ", ".join(f"{name}: {count}" for name, count in counts.items()),
    )
    return counts
