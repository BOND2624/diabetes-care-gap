"""Checks that must all pass before any call is placed."""

from datetime import UTC, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.system_settings import retry_spacing_hours
from app.core.database import as_utc, utc_now
from app.outreach.campaigns import get_gap_codes
from app.outreach.enums import (
    CampaignStatus,
    CareGapStatus,
    EligibilityStatus,
    OutcomeStatus,
    WorkflowStatus,
)
from app.outreach.models import (
    Campaign,
    CampaignMember,
    OutreachAttempt,
    Patient,
    PatientCareGap,
)

VERIFICATION_LOCK_HOURS = 24


def start_of_day(moment: datetime) -> datetime:
    """Days and calling windows follow the server clock, so the server must run on clinic time."""
    local = moment.astimezone()
    return datetime.combine(local.date(), time.min, local.tzinfo).astimezone(UTC)


def calls_today(db: Session, campaign_id: str, moment: datetime) -> int:
    query = (
        select(func.count())
        .select_from(OutreachAttempt)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
        .where(
            CampaignMember.campaign_id == campaign_id,
            OutreachAttempt.dialed_at >= start_of_day(moment),
        )
    )
    return db.scalar(query) or 0


def attempts_for_member(db: Session, campaign_member_id: str) -> int:
    query = select(func.count()).where(OutreachAttempt.campaign_member_id == campaign_member_id)
    return db.scalar(query.select_from(OutreachAttempt)) or 0


def campaign_block_reason(campaign: Campaign, moment: datetime) -> str | None:
    if campaign.status is not CampaignStatus.RUNNING:
        return "campaign_not_running"
    local = moment.astimezone()
    if not campaign.start_date <= local.date() <= campaign.end_date:
        return "outside_campaign_dates"
    if not campaign.calling_window_start <= local.time() <= campaign.calling_window_end:
        return "outside_calling_window"
    return None


def outside_patient_window(patient: Patient, moment: datetime) -> bool:
    """The patient's own calling window, on the same clock as the campaign's. None: no limit."""
    if patient.calling_window_start is None or patient.calling_window_end is None:
        return False
    local_time = moment.astimezone().time()
    return not patient.calling_window_start <= local_time <= patient.calling_window_end


def member_block_reason(
    db: Session,
    campaign: Campaign,
    member: CampaignMember,
    moment: datetime | None = None,
    booked_callback: bool = False,
) -> str | None:
    """`booked_callback`: a callback the patient asked for, booked in the agent's calendar;
    retry spacing does not apply to it. Every other rule does."""
    moment = moment or utc_now()
    if member.eligibility_status is not EligibilityStatus.ELIGIBLE:
        return "not_eligible"
    if member.workflow_status is not WorkflowStatus.OPEN:
        return "workflow_not_open"
    # Re-read consent here: it can be withdrawn after the cohort was built.
    patient = db.get(Patient, member.patient_id)
    if patient is None or not patient.voice_consent:
        return "no_voice_consent"
    if outside_patient_window(patient, moment):
        return "outside_patient_calling_window"
    if not has_open_target_gap(db, campaign, member):
        # E.g. already booked through another campaign: nothing left to call about.
        return "no_open_care_gap"
    if attempts_for_member(db, member.campaign_member_id) >= campaign.max_attempts:
        return "max_attempts_reached"
    if verification_locked(db, member.campaign_member_id, moment):
        return "verification_lock"
    if not booked_callback and too_soon_to_retry(db, member.campaign_member_id, moment):
        return "retry_spacing"
    return None


def has_open_target_gap(db: Session, campaign: Campaign, member: CampaignMember) -> bool:
    """The call is about an open care gap the campaign targets; without one there is no call."""
    query = select(PatientCareGap.care_gap_id).where(
        PatientCareGap.patient_id == member.patient_id,
        PatientCareGap.care_gap_code.in_(get_gap_codes(db, campaign.campaign_id)),
        PatientCareGap.status == CareGapStatus.OPEN,
    )
    return db.scalar(query.limit(1)) is not None


def verification_locked(db: Session, campaign_member_id: str, moment: datetime) -> bool:
    """After a failed identity check, no call for VERIFICATION_LOCK_HOURS, whatever the retry
    spacing setting says: someone may be trying to get at another person's information."""
    last = db.execute(
        select(OutreachAttempt.outcome_status, OutreachAttempt.dialed_at)
        .where(OutreachAttempt.campaign_member_id == campaign_member_id)
        .order_by(OutreachAttempt.dialed_at.desc())
        .limit(1)
    ).first()
    if last is None or last.outcome_status is not OutcomeStatus.VERIFICATION_FAILED:
        return False
    return as_utc(moment) - as_utc(last.dialed_at) < timedelta(hours=VERIFICATION_LOCK_HOURS)


def too_soon_to_retry(db: Session, campaign_member_id: str, moment: datetime) -> bool:
    """The retry_spacing_hours setting: no second call until that long after the last one."""
    spacing = retry_spacing_hours(db)
    if spacing == 0:
        return False
    last = db.scalar(
        select(func.max(OutreachAttempt.dialed_at)).where(
            OutreachAttempt.campaign_member_id == campaign_member_id
        )
    )
    return last is not None and as_utc(moment) - as_utc(last) < timedelta(hours=spacing)
