"""One campaign's view of the agent call plan: its calls per day next to the other campaigns'.

Read-only. Built from `app.outreach.call_planner` (the rules are in docs/agent-call-planner.md):
the campaign page shows it for a saved campaign, and the campaign form for one being created.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.outreach.agent_calendar import WORKDAYS
from app.outreach.call_planner import CallPlan, PlannedKind
from app.outreach.models import Campaign, CampaignMember

UPCOMING = 8  # the campaign's next planned calls listed under the calendar


@dataclass(frozen=True)
class PlanDay:
    day: date
    slots: int  # the agent's 10-minute slots in the Settings calling window
    past: int  # of which already gone (today)
    reserve: int  # kept free of first calls, for callbacks and retries
    made: int  # this campaign: calls made (or in progress)
    callbacks: int  # this campaign: callbacks booked
    first_calls: int  # this campaign: planned first calls
    retries: int  # this campaign: planned retries
    others: int  # every other campaign: calls made, callbacks and planned calls
    free: int  # slots nobody has (the reserve included)
    in_campaign: bool  # the day is inside the campaign's dates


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


def campaign_view(
    db: Session, plan: CallPlan, campaign_id: str, show_days: int
) -> CampaignCallPlan:
    campaign = plan.campaigns.get(campaign_id)
    mine = [c for c in plan.calls if c.campaign_id == campaign_id]
    shown = plan.days[:show_days]
    planned_by_day: dict[date, Counter[tuple[str, PlannedKind]]] = {}
    for call in plan.calls:
        day = call.slot.astimezone().date()
        planned_by_day.setdefault(day, Counter())[(call.campaign_id, call.kind)] += 1

    days = []
    for day in shown:
        made = plan.made.get(day, Counter())
        callbacks = plan.callbacks.get(day, Counter())
        planned = planned_by_day.get(day, Counter())
        firsts = planned[(campaign_id, PlannedKind.FIRST)]
        retries = planned[(campaign_id, PlannedKind.RETRY)]
        everyone = sum(made.values()) + sum(callbacks.values()) + sum(planned.values())
        mine_today = made[campaign_id] + callbacks[campaign_id] + firsts + retries
        slots = plan.slots_per_day.get(day, 0)
        past = plan.past_slots.get(day, 0)
        days.append(
            PlanDay(
                day=day,
                slots=slots,
                past=past,
                reserve=plan.reserve_per_day.get(day, 0) if slots else 0,
                made=made[campaign_id],
                callbacks=callbacks[campaign_id],
                first_calls=firsts,
                retries=retries,
                others=everyone - mine_today,
                free=max(0, slots - past - (everyone - _made_in_past_slots(plan, day))),
                in_campaign=campaign is not None
                and campaign.start_date <= day <= campaign.end_date
                and day.weekday() in WORKDAYS,
            )
        )

    calling_days = sorted({c.slot.astimezone().date() for c in mine})
    window_slots = sum(d.slots - d.past for d in days)
    shown_end = shown[-1] if shown else plan.first_day
    mine_shown = sum(d.made + d.callbacks + d.first_calls + d.retries for d in days)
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
        share_of_agent=round(mine_shown / window_slots, 3) if window_slots else 0.0,
        days=days,
        upcoming=_upcoming(db, mine[:UPCOMING]),
        sharing_with=_sharing(db, plan, campaign_id, shown_end),
    )


def _made_in_past_slots(plan: CallPlan, day: date) -> int:
    """Calls made today in slots already gone: they are counted in `past`, not again."""
    if day != plan.first_day:
        return 0
    return min(sum(plan.made.get(day, Counter()).values()), plan.past_slots.get(day, 0))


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
