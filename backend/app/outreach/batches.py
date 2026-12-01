"""Turns a running campaign into queued jobs, respecting every calling rule."""

from collections import Counter
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp, utc_now
from app.outreach.agent_calendar import room_this_hour
from app.outreach.call_gates import (
    calls_today,
    campaign_block_reason,
    member_block_reason,
)
from app.outreach.call_planner import agent_plan
from app.outreach.campaigns import get_campaign
from app.outreach.enums import (
    CampaignStatus,
    EligibilityStatus,
    WorkflowStatus,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.job_queue import JobQueue, OutreachJob
from app.outreach.models import Campaign, CampaignMember, WorklistItem

AGENT_CALLED_BACK = "The voice agent called back at the booked time."
# Same words as app.conversation.nodes.callbacks.PERSON_CALLBACK (outreach does not import the
# conversation package): a callback a person makes after a call reached its time limit.
PERSON_CALLBACK_PREFIX = "Call time limit reached"


def queue_batch(
    db: Session,
    queue: JobQueue,
    campaign_id: str,
    moment: datetime | None = None,
    hour_room: int | None = None,
    hourly_cap: bool = True,
) -> dict[str, object]:
    """`hour_room`: how many more calls the agent's calendar allows this hour (worked out here
    when not given). `hourly_cap=False` only for the demo seed, which backdates its calls."""
    moment = moment or utc_now()
    campaign = get_campaign(db, campaign_id)
    blocked_campaign = campaign_block_reason(campaign, moment)
    if blocked_campaign is not None:
        return {"queued": 0, "skipped": {blocked_campaign: 1}}

    remaining = campaign.daily_call_limit - calls_today(db, campaign_id, moment)
    if hourly_cap:
        room = room_this_hour(db, moment) if hour_room is None else hour_room
    else:
        room = None
    members = db.scalars(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
        )
    )
    queued = 0
    skipped: Counter[str] = Counter()
    for member in members:
        reason = member_block_reason(db, campaign, member, moment)
        if reason is not None:
            skipped[reason] += 1
        elif queued >= remaining:
            skipped["daily_call_limit_reached"] += 1
        elif room is not None and queued >= room:
            skipped["agent_hour_full"] += 1  # the agent's calendar: this hour is full
        else:
            queue.publish(OutreachJob(campaign_id, member.campaign_member_id, member.patient_id))
            queued += 1
    return {"queued": queued, "skipped": dict(skipped)}


def queue_all_running_campaigns(
    db: Session, queue: JobQueue, moment: datetime | None = None, room: int | None = None
) -> dict[str, dict[str, object]]:
    """The daily scheduler's job. All campaigns share the agent's hour: `room` calls at most."""
    moment = moment or utc_now()
    room = room_this_hour(db, moment) if room is None else room
    campaigns = db.scalars(select(Campaign).where(Campaign.status == CampaignStatus.RUNNING))
    results = {}
    for campaign in campaigns.all():
        result = queue_batch(db, queue, campaign.campaign_id, moment, hour_room=room)
        room -= int(str(result["queued"]))
        results[campaign.campaign_id] = result
    return results


def queue_due_callbacks(
    db: Session, queue: JobQueue, moment: datetime | None = None, room: int | None = None
) -> int:
    """The agent makes the callbacks booked in its calendar that are due (up to now, oldest first:
    one missed on its day, e.g. the server was down or the hour was full, is still made, never
    dropped). The callback item is resolved and the patient goes back into the calls; every
    calling rule still applies, except retry spacing: the patient asked for this call."""
    moment = moment or utc_now()
    room = room_this_hour(db, moment) if room is None else room
    due = db.scalars(
        select(WorklistItem)
        .where(
            WorklistItem.item_type == WorklistItemType.CALLBACK,
            WorklistItem.status != WorklistStatus.RESOLVED,
            WorklistItem.callback_at <= moment,
        )
        .order_by(WorklistItem.callback_at)
    ).all()
    queued = 0
    for item in due:
        if queued >= room:
            break
        if item.reason.startswith(PERSON_CALLBACK_PREFIX):
            continue  # the call ran out of time: a person makes this callback, not the agent
        member = db.get(CampaignMember, item.campaign_member_id)
        if member is None or member.workflow_status is WorkflowStatus.CLOSED:
            continue
        campaign = get_campaign(db, member.campaign_id)
        if campaign_block_reason(campaign, moment) is not None:
            continue
        others_open = db.scalar(
            select(WorklistItem.worklist_item_id).where(
                WorklistItem.campaign_member_id == member.campaign_member_id,
                WorklistItem.worklist_item_id != item.worklist_item_id,
                WorklistItem.status != WorklistStatus.RESOLVED,
            )
        )
        if others_open is not None:
            continue  # e.g. a nurse question still open: a person handles the patient first
        previous = member.workflow_status
        member.workflow_status = WorkflowStatus.OPEN
        reason = member_block_reason(db, campaign, member, moment, booked_callback=True)
        if reason is not None:
            member.workflow_status = previous
            continue
        item.status = WorklistStatus.RESOLVED
        item.resolution_notes = AGENT_CALLED_BACK
        stamp(item, None)
        stamp(member, None)
        log_audit(db, None, "worklist.agent_callback", "worklist_item", item.worklist_item_id)
        queue.publish(
            OutreachJob(
                campaign.campaign_id,
                member.campaign_member_id,
                member.patient_id,
                booked_callback=True,
            )
        )
        queued += 1
    return queued


def queue_planned_calls(db: Session, queue: JobQueue, moment: datetime | None = None) -> int:
    """The call the agent call planner has for the slot under way (app.outreach.call_planner):
    one call per 10-minute slot, shared out between the running campaigns. A planned call that was
    not made in its slot is simply planned again later, so missed calls never pile up. Every
    calling rule is checked again before the call is queued."""
    moment = moment or utc_now()
    queued = 0
    for call in agent_plan(db, moment, show_days=1).due(moment):
        member = db.get(CampaignMember, call.campaign_member_id)
        if member is None:
            continue
        campaign = get_campaign(db, call.campaign_id)
        if campaign_block_reason(campaign, moment) is not None:
            continue
        if member_block_reason(db, campaign, member, moment) is not None:
            continue
        queue.publish(
            OutreachJob(campaign.campaign_id, member.campaign_member_id, member.patient_id)
        )
        queued += 1
    return queued
