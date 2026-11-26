"""Nightly closed-loop check. Unconfirmed visits go back to a person; closed gaps stop outreach."""

from datetime import datetime

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.database import stamp, utc_now
from app.outreach.enums import (
    AppointmentStatus,
    CareGapStatus,
    EligibilityStatus,
    WorkflowStatus,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.models import (
    Appointment,
    Campaign,
    CampaignCareGap,
    CampaignMember,
    OutreachAttempt,
    PatientCareGap,
    WorklistItem,
)
from app.outreach.worklist import create_item

NEEDS_FOLLOW_UP_REASON = "Attendance not confirmed"


def _has_open_follow_up(db: Session, campaign_member_id: str) -> bool:
    query = select(
        exists().where(
            WorklistItem.campaign_member_id == campaign_member_id,
            WorklistItem.item_type == WorklistItemType.FOLLOW_UP,
            WorklistItem.status != WorklistStatus.RESOLVED,
        )
    )
    return bool(db.scalar(query))


def _queue_unconfirmed_visits(db: Session, moment: datetime) -> int:
    appointments = db.scalars(
        select(Appointment).where(
            Appointment.appointment_start < moment,
            Appointment.status.in_((AppointmentStatus.BOOKED, AppointmentStatus.NO_SHOW)),
        )
    ).all()
    created = 0
    for appointment in appointments:
        if _has_open_follow_up(db, appointment.campaign_member_id):
            continue
        create_item(
            db,
            None,
            appointment.campaign_member_id,
            WorklistItemType.FOLLOW_UP,
            NEEDS_FOLLOW_UP_REASON,
        )
        created += 1
    return created


def _close_finished_members(db: Session) -> int:
    campaign_gap_codes = select(CampaignCareGap.care_gap_code).where(
        CampaignCareGap.campaign_id == CampaignMember.campaign_id
    )
    open_gap_exists = exists().where(
        PatientCareGap.patient_id == CampaignMember.patient_id,
        PatientCareGap.care_gap_code.in_(campaign_gap_codes),
        PatientCareGap.status != CareGapStatus.CLOSED,
    )
    members = db.scalars(
        select(CampaignMember).where(
            CampaignMember.workflow_status != WorkflowStatus.CLOSED, ~open_gap_exists
        )
    ).all()
    for member in members:
        member.workflow_status = WorkflowStatus.CLOSED
        stamp(member, None)
    return len(members)


RETRIES_EXHAUSTED_REASON = "Call attempts used up: reach the patient another way"


def _hand_over_exhausted_retries(db: Session) -> int:
    """Scenario 33: a patient whose call attempts are all used up was skipped by the call gates
    forever and nobody followed up. Now they are paused and handed to a person once."""
    attempts = (
        select(func.count())
        .select_from(OutreachAttempt)
        .where(OutreachAttempt.campaign_member_id == CampaignMember.campaign_member_id)
        .scalar_subquery()
    )
    members = db.scalars(
        select(CampaignMember)
        .join(Campaign, Campaign.campaign_id == CampaignMember.campaign_id)
        .where(
            CampaignMember.workflow_status == WorkflowStatus.OPEN,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            attempts >= Campaign.max_attempts,
        )
    ).all()
    for member in members:
        member.workflow_status = WorkflowStatus.PAUSED
        stamp(member, None)
        create_item(
            db,
            None,
            member.campaign_member_id,
            WorklistItemType.FOLLOW_UP,
            RETRIES_EXHAUSTED_REASON,
        )
    return len(members)


def run_nightly_closure(db: Session, moment: datetime | None = None) -> dict[str, int]:
    moment = moment or utc_now()
    return {
        "follow_ups_created": _queue_unconfirmed_visits(db, moment),
        "members_closed": _close_finished_members(db),
        "retries_exhausted": _hand_over_exhausted_retries(db),
    }
