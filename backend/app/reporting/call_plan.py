"""One campaign's view of the agent call plan: its calls per day next to the other campaigns'.

Read-only. Built from `app.outreach.call_planner` (the rules are in docs/agent-call-planner.md):
the campaign page shows it for a saved campaign, and the campaign form for one being created.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.outreach.agent_calendar import WORKDAYS, call_slots, slot_of
from app.outreach.call_planner import CallPlan, PlannedKind
from app.outreach.enums import WorklistItemType, WorklistStatus
from app.outreach.models import Campaign, CampaignMember, OutreachAttempt, WorklistItem

UPCOMING = 8  # the campaign's next planned calls listed under the calendar


class SlotState(StrEnum):
    """What happens in one of the agent's 10-minute slots, as one campaign sees it."""

    MADE = "made"  # this campaign: a call made (or in progress)
    CALLBACK = "callback"  # this campaign: a callback booked
    FIRST = "first"  # this campaign: a planned first call
    RETRY = "retry"  # this campaign: a planned retry
    OTHER = "other"  # another campaign's call (made, booked or planned)
    FREE = "free"  # nobody's: still open
    MISSED = "missed"  # the slot has passed and no call was made in it


@dataclass(frozen=True)
class PlanDay:
    day: date
    slots: int  # the agent's 10-minute slots in the Settings calling window
    first_slot: datetime | None  # UTC start of the first slot; each next one is 10 minutes later
    states: list[str]  # one SlotState per slot, in time order
    past: int  # slots already gone
    reserve: int  # kept free of first calls, for callbacks and retries
    made: int  # this campaign: calls made (or in progress)
    callbacks: int  # this campaign: callbacks booked
    first_calls: int  # this campaign: planned first calls
    retries: int  # this campaign: planned retries
    others: int  # every other campaign: calls made, callbacks and planned calls
    free: int  # slots nobody has yet (the reserve included)
    missed: int  # slots that passed with no call in them
    in_campaign: bool  # a calling day inside the campaign's dates
    is_past: bool  # a day before today (what happened, not a plan)


@dataclass(frozen=True)
class PlanCall:
    starts_at: datetime  # UTC
    kind: PlannedKind
    patient_id: str | None  # the MRN; None for the form's stand-in patients


@dataclass(frozen=True)
class SharingCampaign:
    campaign_id: str
    campaign_name: str
    planned: int  # its planned calls in the days shown


@dataclass
class CampaignCallPlan:
    patients_to_call: int  # patients with a call still to make (first call or retry)
    planned: int  # of them, planned in the weeks ahead
    first_calls: int
    retries: int
    wont_fit: int  # no free slot before the campaign's end date
    later: int  # past the planning horizon: planned as the days come
    first_call_day: date | None
    last_call_day: date | None
    calls_per_day: float  # planned calls per calling day, on average
    share_of_agent: float  # of the agent's slots in the days shown, the share this campaign has
    days: list[PlanDay] = field(default_factory=list)
    upcoming: list[PlanCall] = field(default_factory=list)
    sharing_with: list[SharingCampaign] = field(default_factory=list)


PAST_DAYS = 5  # the campaign's last working days shown before today, with what happened in them


def campaign_view(
    db: Session, plan: CallPlan, campaign_id: str, show_days: int
) -> CampaignCallPlan:
    campaign = plan.campaigns.get(campaign_id)
    mine = [c for c in plan.calls if c.campaign_id == campaign_id]
    shown = [*_past_days(plan, campaign_id), *plan.days[:show_days]]
    now_slot = slot_of(plan.now)
    taken = _firm_slots(db, shown) if shown else {}
    for call in plan.calls:
        taken[call.slot] = (call.campaign_id, SlotState(call.kind.value))

    days = []
    for day in shown:
        slots = call_slots(db, day)
        states = []
        for slot in slots:
            owner = taken.get(slot)
            if owner is None:
                states.append(SlotState.MISSED if slot < now_slot else SlotState.FREE)
            elif owner[0] == campaign_id:
                states.append(owner[1])
            else:
                states.append(SlotState.OTHER)
        count = Counter(states)
        days.append(
            PlanDay(
                day=day,
                slots=len(slots),
                first_slot=slots[0] if slots else None,
                states=[state.value for state in states],
                past=sum(1 for slot in slots if slot < now_slot),
                reserve=plan.reserve_per_day.get(day, 0) if slots else 0,
                made=count[SlotState.MADE],
                callbacks=count[SlotState.CALLBACK],
                first_calls=count[SlotState.FIRST],
                retries=count[SlotState.RETRY],
                others=count[SlotState.OTHER],
                free=count[SlotState.FREE],
                missed=count[SlotState.MISSED],
                in_campaign=campaign is not None
                and campaign.start_date <= day <= campaign.end_date
                and day.weekday() in WORKDAYS,
                is_past=day < plan.first_day,
            )
        )

    calling_days = sorted({c.slot.astimezone().date() for c in mine})
    ahead = [d for d in days if not d.is_past]
    window_slots = sum(d.slots - d.past for d in ahead)
    mine_ahead = sum(d.callbacks + d.first_calls + d.retries for d in ahead)
    shown_end = shown[-1] if shown else plan.first_day
    return CampaignCallPlan(
        patients_to_call=plan.needs[campaign_id],
        planned=len(mine),
        first_calls=sum(1 for c in mine if c.kind is PlannedKind.FIRST),
        retries=sum(1 for c in mine if c.kind is PlannedKind.RETRY),
        wont_fit=plan.unplaced[campaign_id],
        later=plan.beyond_horizon[campaign_id],
        first_call_day=calling_days[0] if calling_days else None,
        last_call_day=calling_days[-1] if calling_days else None,
        calls_per_day=round(len(mine) / len(calling_days), 1) if calling_days else 0.0,
        share_of_agent=round(mine_ahead / window_slots, 3) if window_slots else 0.0,
        days=days,
        upcoming=_upcoming(db, mine[:UPCOMING]),
        sharing_with=_sharing(db, plan, campaign_id, shown_end),
    )


def _past_days(plan: CallPlan, campaign_id: str) -> list[date]:
    """The campaign's last few working days before today, so the page shows what happened in them
    (calls made, and the time that passed with no call)."""
    campaign = plan.campaigns.get(campaign_id)
    if campaign is None:
        return []
    days: list[date] = []
    day = plan.first_day - timedelta(days=1)
    while len(days) < PAST_DAYS and day >= campaign.start_date:
        if day.weekday() in WORKDAYS and day <= campaign.end_date:
            days.append(day)
        day -= timedelta(days=1)
    return sorted(days)


def _firm_slots(db: Session, days: list[date]) -> dict[datetime, tuple[str, SlotState]]:
    """Calls made and callbacks booked in these days, by slot: (campaign, made or callback)."""
    begin = datetime.combine(days[0], time.min).astimezone().astimezone(UTC)
    end = datetime.combine(days[-1] + timedelta(days=1), time.min).astimezone().astimezone(UTC)
    taken: dict[datetime, tuple[str, SlotState]] = {}
    for moment, campaign_id in db.execute(
        select(OutreachAttempt.dialed_at, CampaignMember.campaign_id)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
        .where(OutreachAttempt.dialed_at >= begin, OutreachAttempt.dialed_at < end)
    ):
        taken[slot_of(moment)] = (campaign_id, SlotState.MADE)
    for moment, campaign_id in db.execute(
        select(WorklistItem.callback_at, CampaignMember.campaign_id)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == WorklistItem.campaign_member_id,
        )
        .where(
            WorklistItem.item_type == WorklistItemType.CALLBACK,
            WorklistItem.status != WorklistStatus.RESOLVED,
            WorklistItem.callback_at >= begin,
            WorklistItem.callback_at < end,
        )
    ):
        taken.setdefault(slot_of(moment), (campaign_id, SlotState.CALLBACK))
    return taken


def _upcoming(db: Session, calls: list) -> list[PlanCall]:
    member_ids = [c.campaign_member_id for c in calls if c.campaign_member_id]
    patients = dict(
        db.execute(
            select(CampaignMember.campaign_member_id, CampaignMember.patient_id).where(
                CampaignMember.campaign_member_id.in_(member_ids)
            )
        ).all()
    )
    return [
        PlanCall(c.slot, c.kind, patients.get(c.campaign_member_id or ""))
        for c in calls
    ]


def _sharing(db: Session, plan: CallPlan, campaign_id: str, until: date) -> list[SharingCampaign]:
    counts = Counter(
        c.campaign_id
        for c in plan.calls
        if c.campaign_id != campaign_id and c.slot.astimezone().date() <= until
    )
    others = [cid for cid in plan.campaigns if cid != campaign_id]
    names = dict(
        db.execute(
            select(Campaign.campaign_id, Campaign.campaign_name).where(
                Campaign.campaign_id.in_(others)
            )
        ).all()
    )
    return sorted(
        (SharingCampaign(cid, names.get(cid, cid), counts[cid]) for cid in others),
        key=lambda s: (-s.planned, s.campaign_name),
    )
