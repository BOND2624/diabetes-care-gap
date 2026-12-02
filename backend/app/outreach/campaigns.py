"""Campaign lifecycle. All status changes go through change_status."""

from collections.abc import Sequence
from datetime import date, time
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.access.models import AuditEvent
from app.access.system_settings import list_settings
from app.core.database import stamp, utc_now
from app.core.errors import ApiError, not_found
from app.outreach.enums import CampaignMode, CampaignStatus, EligibilityStatus, WorkflowStatus
from app.outreach.models import Campaign, CampaignCareGap, CampaignMember, CareGapType
from app.outreach.scenarios import assign_scenarios

NEXT_STATUS = {
    CampaignStatus.DRAFT: CampaignStatus.SUBMITTED,
    CampaignStatus.SUBMITTED: CampaignStatus.APPROVED,
    CampaignStatus.APPROVED: CampaignStatus.RUNNING,
    CampaignStatus.RUNNING: CampaignStatus.COMPLETED,
}
ACTION_NAMES = {
    CampaignStatus.SUBMITTED: "campaign.submit",
    CampaignStatus.APPROVED: "campaign.approve",
    CampaignStatus.RUNNING: "campaign.start",
    CampaignStatus.COMPLETED: "campaign.complete",
}


def get_campaign(db: Session, campaign_id: str) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise not_found("Campaign")
    return campaign


def get_gap_codes(db: Session, campaign_id: str) -> list[str]:
    query = select(CampaignCareGap.care_gap_code).where(CampaignCareGap.campaign_id == campaign_id)
    return list(db.scalars(query))


def _replace_gap_codes(db: Session, actor_id: str, campaign_id: str, gap_codes: list[str]) -> None:
    # One care gap per campaign (agreed on review): one clear goal, one kind of visit to book.
    if not gap_codes:
        raise ApiError(422, "no_care_gaps", "A campaign needs a care gap")
    if len(set(gap_codes)) > 1:
        raise ApiError(
            422, "one_care_gap", "A campaign closes one care gap; create one campaign per care gap"
        )
    known = set(db.scalars(select(CareGapType.care_gap_code).where(CareGapType.is_active)))
    unknown = set(gap_codes) - known
    if unknown:
        raise ApiError(422, "unknown_care_gap", f"Unknown care gaps: {sorted(unknown)}")
    db.execute(delete(CampaignCareGap).where(CampaignCareGap.campaign_id == campaign_id))
    for code in set(gap_codes):
        link = CampaignCareGap(campaign_id=campaign_id, care_gap_code=code)
        stamp(link, actor_id)
        db.add(link)


def _check_schedule(campaign: Campaign) -> None:
    if campaign.end_date < campaign.start_date:
        raise ApiError(422, "invalid_dates", "End date is before the start date")
    if campaign.calling_window_end <= campaign.calling_window_start:
        raise ApiError(422, "invalid_calling_window", "The calling window must end after it starts")


def create_campaign(
    db: Session,
    actor_id: str,
    campaign_name: str,
    start_date: date,
    end_date: date,
    gap_codes: list[str],
    calling_window_start: time | None = None,
    calling_window_end: time | None = None,
    max_attempts: int | None = None,
    daily_call_limit: int | None = None,
    description: str = "",
    mode: CampaignMode = CampaignMode.NORMAL,
) -> Campaign:
    defaults = list_settings(db)
    campaign = Campaign(
        mode=mode,
        campaign_name=campaign_name,
        description=description.strip(),
        start_date=start_date,
        end_date=end_date,
        calling_window_start=calling_window_start
        or time.fromisoformat(defaults["calling_window_start"]),
        calling_window_end=calling_window_end or time.fromisoformat(defaults["calling_window_end"]),
        max_attempts=max_attempts or int(defaults["max_attempts"]),
        daily_call_limit=daily_call_limit or int(defaults["daily_call_limit"]),
        created_by=actor_id,
    )
    _check_schedule(campaign)
    stamp(campaign, actor_id)
    db.add(campaign)
    db.flush()
    _replace_gap_codes(db, actor_id, campaign.campaign_id, gap_codes)
    log_audit(db, actor_id, "campaign.create", "campaign", campaign.campaign_id)
    return campaign


def _clear_members(db: Session, actor_id: str, campaign_id: str) -> None:
    """The care gaps changed, so the list built for the old ones no longer applies.

    Only reached for a draft, which has never been called: its members have no calls,
    worklist items or appointments.
    """
    removed = db.execute(
        delete(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
    ).rowcount
    if removed:
        log_audit(
            db,
            actor_id,
            "campaign.clear_members",
            "campaign",
            campaign_id,
            f"Care gaps changed: member list of {removed} cleared; build it again",
        )


def update_draft(db: Session, actor_id: str, campaign_id: str, values: dict[str, Any]) -> Campaign:
    campaign = get_campaign(db, campaign_id)
    if campaign.status is not CampaignStatus.DRAFT:
        raise ApiError(409, "not_draft", "Only a draft campaign can be edited")
    gap_codes = values.pop("gap_codes", None)
    if gap_codes is not None:
        changed_gaps = set(gap_codes) != set(get_gap_codes(db, campaign_id))
        _replace_gap_codes(db, actor_id, campaign_id, gap_codes)
        if changed_gaps:
            _clear_members(db, actor_id, campaign_id)
    for field, value in values.items():
        if value is None:
            continue  # PATCH: a null leaves the stored value as it is
        setattr(campaign, field, value)
    _check_schedule(campaign)
    stamp(campaign, actor_id)
    log_audit(db, actor_id, "campaign.update", "campaign", campaign_id)
    return campaign


def change_status(db: Session, actor_id: str, campaign_id: str, target: CampaignStatus) -> Campaign:
    campaign = get_campaign(db, campaign_id)
    if NEXT_STATUS.get(campaign.status) is not target:
        message = f"Cannot move from {campaign.status.value} to {target.value}"
        raise ApiError(409, "invalid_status_change", message)
    needs_members = (CampaignStatus.SUBMITTED, CampaignStatus.RUNNING)
    if target in needs_members and _eligible_members(db, campaign_id) == 0:
        # The Admin approves a real list, and a "running" campaign always has someone to call.
        # The list is built while a draft, so an empty submitted campaign could never start.
        raise ApiError(
            409, "no_eligible_members", "Build the member list first: nobody is eligible to call"
        )
    if target is CampaignStatus.APPROVED:
        campaign.approved_by = actor_id
    campaign.status = target
    stamp(campaign, actor_id)
    log_audit(db, actor_id, ACTION_NAMES[target], "campaign", campaign_id)
    if target is CampaignStatus.RUNNING:
        assign_scenarios(db, actor_id, campaign)  # automated: each simulated patient's scenario
    return campaign


def _eligible_members(db: Session, campaign_id: str) -> int:
    query = (
        select(func.count())
        .select_from(CampaignMember)
        .where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
        )
    )
    return db.scalar(query) or 0


# Draft -> Running -> Completed (agreed on review). A coordinator creates a draft; the Admin
# approves it, which starts it at once (calls still wait for its start date and calling window),
# or rejects it with a reason. Submitted and Approved remain only for campaigns made before.
APPROVABLE = (CampaignStatus.DRAFT, CampaignStatus.SUBMITTED, CampaignStatus.APPROVED)


def approve_and_start(db: Session, actor_id: str, campaign_id: str) -> Campaign:
    """The Admin's Approve: a draft (or an older submitted/approved campaign) goes to Running."""
    campaign = get_campaign(db, campaign_id)
    if campaign.status not in APPROVABLE:
        message = f"Only a draft campaign can be approved, not {campaign.status.value}"
        raise ApiError(409, "invalid_status_change", message)
    if _eligible_members(db, campaign_id) == 0:
        raise ApiError(
            409, "no_eligible_members", "Nobody is eligible to call for this campaign's care gap"
        )
    campaign.approved_by = actor_id
    campaign.status = CampaignStatus.RUNNING
    stamp(campaign, actor_id)
    log_audit(db, actor_id, "campaign.approve", "campaign", campaign_id)
    log_audit(db, actor_id, "campaign.start", "campaign", campaign_id)
    assign_scenarios(db, actor_id, campaign)  # automated: each simulated patient's scenario
    return campaign


def reject(db: Session, actor_id: str, campaign_id: str, reason: str) -> Campaign:
    """The Admin's Reject: the campaign stays (or goes back to) a draft, with the reason shown to
    the coordinator, who can edit it for the Admin to look at again. Kept in the audit log."""
    reason = reason.strip()
    if not reason:
        raise ApiError(422, "reason_required", "Say why the campaign is rejected")
    campaign = get_campaign(db, campaign_id)
    if campaign.status not in APPROVABLE:
        message = f"Only a draft campaign can be rejected, not {campaign.status.value}"
        raise ApiError(409, "invalid_status_change", message)
    campaign.status = CampaignStatus.DRAFT
    stamp(campaign, actor_id)
    log_audit(db, actor_id, "campaign.reject", "campaign", campaign_id, reason)
    return campaign


def complete_ended_campaigns(db: Session, today: date) -> int:
    """The status follows the dates: a running campaign whose end date has passed becomes
    Completed on its own (run by the nightly job). Drafts are left as they are. Returns how many
    were completed; each is in the audit log, done by the system."""
    ended = db.scalars(
        select(Campaign).where(Campaign.status == CampaignStatus.RUNNING, Campaign.end_date < today)
    ).all()
    for campaign in ended:
        campaign.status = CampaignStatus.COMPLETED
        stamp(campaign, None)
        log_audit(
            db,
            None,
            "campaign.complete",
            "campaign",
            campaign.campaign_id,
            f"End date {campaign.end_date.isoformat()} passed",
        )
    return len(ended)


def send_back(db: Session, actor_id: str, campaign_id: str, reason: str) -> Campaign:
    """An Admin returns a submitted campaign to draft. The reason is kept in the audit log."""
    reason = reason.strip()
    if not reason:
        raise ApiError(422, "reason_required", "Say why the campaign is being sent back")
    campaign = get_campaign(db, campaign_id)
    if campaign.status is not CampaignStatus.SUBMITTED:
        message = f"Only a submitted campaign can be sent back, not {campaign.status.value}"
        raise ApiError(409, "invalid_status_change", message)
    campaign.status = CampaignStatus.DRAFT
    stamp(campaign, actor_id)
    log_audit(db, actor_id, "campaign.send_back", "campaign", campaign_id, reason)
    return campaign


def reopen(db: Session, actor_id: str, campaign_id: str, reason: str) -> Campaign:
    """An Admin puts a completed campaign back to running, e.g. when it was completed by
    mistake. Only while its dates have not ended (otherwise: a new campaign); the reason is
    kept in the audit log. Members, calls and outcomes are untouched, so calling resumes where
    it stopped, under every usual calling rule."""
    reason = reason.strip()
    if not reason:
        raise ApiError(422, "reason_required", "Say why the campaign is being reopened")
    campaign = get_campaign(db, campaign_id)
    if campaign.status is not CampaignStatus.COMPLETED:
        message = f"Only a completed campaign can be reopened, not {campaign.status.value}"
        raise ApiError(409, "invalid_status_change", message)
    if campaign.end_date < utc_now().astimezone().date():
        raise ApiError(
            409,
            "campaign_dates_passed",
            "This campaign's dates have ended; create a new campaign instead",
        )
    campaign.status = CampaignStatus.RUNNING
    stamp(campaign, actor_id)
    log_audit(db, actor_id, "campaign.reopen", "campaign", campaign_id, reason)
    return campaign


def send_back_reason(db: Session, campaign: Campaign) -> str | None:
    """The reason, while the campaign is a draft that an Admin rejected (or sent back) and that
    has not been edited or resubmitted since."""
    if campaign.status is not CampaignStatus.DRAFT:
        return None
    returned = ("campaign.send_back", "campaign.reject")
    latest = db.scalar(
        select(AuditEvent)
        .where(
            AuditEvent.resource_type == "campaign",
            AuditEvent.resource_id == campaign.campaign_id,
            AuditEvent.action_type.in_(("campaign.submit", "campaign.update", *returned)),
        )
        .order_by(AuditEvent.occurred_at.desc())
        .limit(1)
    )
    if latest is None or latest.action_type not in returned:
        return None
    return latest.change_description


def list_members(db: Session, campaign_id: str) -> Sequence[CampaignMember]:
    get_campaign(db, campaign_id)
    return db.scalars(select(CampaignMember).where(CampaignMember.campaign_id == campaign_id)).all()


def set_member_workflow(
    db: Session, actor_id: str, member_id: str, workflow_status: WorkflowStatus
) -> CampaignMember:
    member = db.get(CampaignMember, member_id)
    if member is None:
        raise not_found("Campaign member")
    member.workflow_status = workflow_status
    stamp(member, actor_id)
    log_audit(
        db, actor_id, "campaign_member.update", "campaign_member", member_id, workflow_status.value
    )
    return member
