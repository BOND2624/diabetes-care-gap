"""The agent call planner: which patient the voice agent calls in which 10-minute slot.

One agent serves every running campaign, one call per 10-minute slot (`agent_calendar`). The
planner shares those slots out for the weeks ahead (docs/agent-call-planner.md has the rules and
the scenarios):

  firm      calls made or in progress, and callbacks with a time (the patient chose it, or a
            coordinator set it). Never moved: the planner plans around them.
  planned   the agent's own choice: a patient's first call, or a retry after an unanswered call.
            Worked out again on every read from what is saved, so any change (a campaign approved,
            patients added or removed, a callback booked, a call unanswered, Settings) is already
            in the next plan. The calling job makes the call the plan has for the current slot.

Each working day, in order: retries first (earliest due first, any free slot); a reserve of the
day's slots is kept for callbacks and retries; the rest of the day's first calls are shared
between the campaigns in proportion to their urgency (patients still to call / calling days
left), capped by what each needs, its daily call limit and its calling window; on a campaign's
last calling day its first calls may use the reserve; the narrowest calling hours pick first.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.system_settings import retry_spacing_hours
from app.core.database import as_utc
from app.outreach.agent_calendar import (
    CALL_SLOT_MINUTES,
    WORKDAYS,
    Calendar,
    call_slots,
    slot_of,
)
from app.outreach.call_gates import VERIFICATION_LOCK_HOURS
from app.outreach.enums import (
    CampaignStatus,
    CareGapStatus,
    EligibilityStatus,
    OutcomeStatus,
    WorkflowStatus,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.models import (
    Campaign,
    CampaignCareGap,
    CampaignMember,
    OutreachAttempt,
    Patient,
    PatientCareGap,
    WorklistItem,
)

# Of each day's slots, this share is kept free of first calls: room for the callbacks patients ask
# for and for retries (an unanswered call today needs a slot on a later day).
RESERVE_SHARE = 0.2
# How far ahead the agent's calls are planned. A longer campaign is planned as the days come.
HORIZON_DAYS = 42
SLOT = timedelta(minutes=CALL_SLOT_MINUTES)
PREVIEW_ID = "preview"  # the campaign being created in the form (not saved yet)
WHOLE_DAY = (time.min, time.max)


class PlannedKind(StrEnum):
    FIRST = "first"  # the patient's first call
    RETRY = "retry"  # the next try after an unanswered call


@dataclass(frozen=True)
class PlanCampaign:
    """What the planner needs to know about a campaign."""

    campaign_id: str
    start_date: date
    end_date: date
    calling_start: time
    calling_end: time
    daily_limit: int
    max_attempts: int

    @classmethod
    def of(cls, campaign: Campaign) -> PlanCampaign:
        return cls(
            campaign.campaign_id,
            campaign.start_date,
            campaign.end_date,
            campaign.calling_window_start,
            campaign.calling_window_end,
            campaign.daily_call_limit,
            campaign.max_attempts,
        )


@dataclass
class Need:
    """One call a patient still needs: their first, or their next retry."""

    campaign_id: str
    campaign_member_id: str | None  # None for the form's stand-in patients
    kind: PlannedKind
    earliest: datetime  # UTC: not before this (campaign start, retry spacing, identity lock)
    window: tuple[time, time]  # the patient's own calling hours (or the whole day)
    order: tuple[object, ...]  # most overdue care gap first, then MRN


@dataclass(frozen=True)
class PlannedCall:
    campaign_id: str
    campaign_member_id: str | None
    slot: datetime  # UTC start of the 10-minute slot
    kind: PlannedKind


@dataclass
class CallPlan:
    """The plan for every campaign it was asked about, from `first_day` for `days` days."""

    now: datetime
    first_day: date
    days: list[date]
    campaigns: dict[str, PlanCampaign]
    calls: list[PlannedCall] = field(default_factory=list)
    needs: Counter[str] = field(default_factory=Counter)  # calls still needed, per campaign
    # Calls that fit nowhere before the campaign's end date (or the planning horizon).
    unplaced: Counter[str] = field(default_factory=Counter)
    beyond_horizon: Counter[str] = field(default_factory=Counter)
    # Per day: every 10-minute slot in the Settings window, and the reserve kept back.
    slots_per_day: dict[date, int] = field(default_factory=dict)
    reserve_per_day: dict[date, int] = field(default_factory=dict)
    # Per day and campaign: firm calls (made, in progress, callbacks). Key None: not a campaign's.
    made: dict[date, Counter[str | None]] = field(default_factory=dict)
    callbacks: dict[date, Counter[str | None]] = field(default_factory=dict)
    past_slots: dict[date, int] = field(default_factory=dict)  # today's slots already gone

    def for_member(self, campaign_member_id: str) -> PlannedCall | None:
        return next((c for c in self.calls if c.campaign_member_id == campaign_member_id), None)

    def due(self, moment: datetime) -> list[PlannedCall]:
        """The planned calls whose slot has come (the job makes them now)."""
        return [c for c in self.calls if c.slot <= as_utc(moment)]


def _local(moment: datetime) -> datetime:
    return as_utc(moment).astimezone()


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time.min).astimezone().astimezone(UTC)


def _fits(slot: datetime, window: tuple[time, time]) -> bool:
    start, end = window
    moment = _local(slot).time()
    return start <= moment < end or (end == time.max and moment >= start)


def _width(window: tuple[time, time]) -> int:
    start, end = window
    return (end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)


def _overlap(a: tuple[time, time], b: tuple[time, time]) -> tuple[time, time]:
    return max(a[0], b[0]), min(a[1], b[1])


class _Day:
    """The agent's free slots on one day while it is being planned."""

    def __init__(self, slots: list[datetime], taken: Calendar, not_before: datetime) -> None:
        self.slots = [s for s in slots if s >= not_before and taken.is_free(s)]
        self._calendar = taken

    def first_fit(self, after: datetime, window: tuple[time, time]) -> datetime | None:
        for slot in self.slots:
            if slot >= after and _fits(slot, window) and self._calendar.is_free(slot):
                return slot
        return None

    def take(self, slot: datetime) -> None:
        self.slots.remove(slot)
        self._calendar.take(slot)

    def free(self) -> int:
        return sum(1 for s in self.slots if self._calendar.is_free(s))

    def free_in(self, window: tuple[time, time]) -> int:
        return sum(1 for s in self.slots if _fits(s, window) and self._calendar.is_free(s))


def _shares(room: int, weights: dict[str, float], caps: dict[str, int]) -> dict[str, int]:
    """Splits `room` slots in proportion to `weights` (highest averages, so the split is fair in
    whole calls), never giving a campaign more than its cap; what one can't use goes to the rest."""
    given = dict.fromkeys(weights, 0)
    for _ in range(room):
        open_ = [c for c in weights if given[c] < caps.get(c, 0) and weights[c] > 0]
        if not open_:
            break
        best = max(open_, key=lambda c: (weights[c] / (given[c] + 1), c))
        given[best] += 1
    return given


def _calling_days(first: date, last: date) -> int:
    return sum(
        1 for i in range((last - first).days + 1) if (first + timedelta(i)).weekday() in WORKDAYS
    )


def _last_calling_day(campaign: PlanCampaign) -> date:
    day = campaign.end_date
    while day.weekday() not in WORKDAYS and day > campaign.start_date:
        day -= timedelta(days=1)
    return day


class _DayPlan:
    """Shares out one day of the agent's slots (the steps in the module docstring)."""

    def __init__(
        self,
        plan: CallPlan,
        day: date,
        agent: _Day,
        active: list[PlanCampaign],
        firsts: dict[str, list[Need]],
        placed: set[int],
    ) -> None:
        self.plan = plan
        self.day = day
        self.agent = agent
        self.active = active
        self.firsts = firsts
        self.placed = placed
        self.end_of_day = _day_start(day + timedelta(days=1))
        made = plan.made.get(day, Counter())
        callbacks = plan.callbacks.get(day, Counter())
        self.used: Counter[str] = Counter(
            {c.campaign_id: made[c.campaign_id] + callbacks[c.campaign_id] for c in active}
        )

    def room_for(self, c: PlanCampaign) -> int:
        """How many more calls the campaign's daily call limit allows today."""
        return c.daily_limit - self.used[c.campaign_id]

    def place(self, need: Need, c: PlanCampaign) -> bool:
        window = _overlap((c.calling_start, c.calling_end), need.window)
        slot = self.agent.first_fit(need.earliest, window)
        if slot is None:
            return False
        self.agent.take(slot)
        self.used[c.campaign_id] += 1
        self.placed.add(id(need))
        self.plan.calls.append(PlannedCall(c.campaign_id, need.campaign_member_id, slot, need.kind))
        return True

    def waiting(self, c: PlanCampaign) -> list[Need]:
        """The campaign's first calls not placed yet that may be made today."""
        return [
            n
            for n in self.firsts[c.campaign_id]
            if id(n) not in self.placed and n.earliest < self.end_of_day
        ]

    def run(self, retries: list[Need], reserve: int, plan_until: date) -> None:
        by_id = {c.campaign_id: c for c in self.active}

        # 1. Retries, earliest due first: any free slot.
        retried = 0
        for need in retries:
            c = by_id.get(need.campaign_id)
            if c is None or id(need) in self.placed or need.earliest >= self.end_of_day:
                continue
            if self.room_for(c) > 0 and self.place(need, c):
                retried += 1

        # 2. The reserve still to keep free: today's callbacks and retries already use part of it.
        callbacks_today = sum(self.plan.callbacks.get(self.day, Counter()).values())
        reserve_left = max(0, reserve - callbacks_today - retried)
        room = max(0, self.agent.free() - reserve_left)

        # 3. First calls shared by urgency: patients still to call / calling days left.
        weights: dict[str, float] = {}
        caps: dict[str, int] = {}
        for c in self.active:
            ready = self.waiting(c)
            if not ready:
                continue
            still = sum(1 for n in self.firsts[c.campaign_id] if id(n) not in self.placed)
            left = max(1, _calling_days(self.day, min(c.end_date, plan_until)))
            weights[c.campaign_id] = still / left
            caps[c.campaign_id] = min(
                len(ready),
                max(0, self.room_for(c)),
                self.agent.free_in((c.calling_start, c.calling_end)),
            )
        quotas = _shares(room, weights, caps)
        picks = [
            (need, by_id[cid])
            for cid, quota in quotas.items()
            for need in self.waiting(by_id[cid])[:quota]
        ]
        # The narrowest calling hours pick first, so as many calls as possible fit.
        picks.sort(
            key=lambda p: (
                _width(_overlap((p[1].calling_start, p[1].calling_end), p[0].window)),
                -weights[p[1].campaign_id],
                p[0].order,
            )
        )
        room -= sum(1 for need, c in picks if self.place(need, c))

        # 4. Room a campaign could not use (its hours were full) goes to the others.
        for cid in sorted(weights, key=lambda k: -weights[k]):
            c = by_id[cid]
            for need in self.waiting(c):
                if room <= 0 or self.room_for(c) <= 0:
                    break
                if self.place(need, c):
                    room -= 1

        # 5. A campaign's last calling day: no retry could follow, so the reserve is released.
        for c in self.active:
            if self.day != _last_calling_day(c):
                continue
            for need in self.waiting(c):
                if self.room_for(c) <= 0:
                    break
                self.place(need, c)


class Planner:
    """Builds one CallPlan. Read once from the database; nothing is written."""

    def __init__(self, db: Session, now: datetime) -> None:
        self.db = db
        self.now = as_utc(now)
        self.now_slot = slot_of(self.now)
        self.today = _local(self.now).date()
        self.spacing = timedelta(hours=retry_spacing_hours(db))
        self.lock = timedelta(hours=VERIFICATION_LOCK_HOURS)

    # ---- what is asked for -------------------------------------------------------------------

    def running(self, ignore: frozenset[str] = frozenset()) -> list[Campaign]:
        return [
            c
            for c in self.db.scalars(
                select(Campaign)
                .where(Campaign.status == CampaignStatus.RUNNING, Campaign.end_date >= self.today)
                .order_by(Campaign.start_date, Campaign.campaign_id)
            )
            if c.campaign_id not in ignore
        ]

    def needs_of(self, campaigns: list[Campaign]) -> list[Need]:
        """Every call the campaigns' patients still need, each patient's next one."""
        if not campaigns:
            return []
        by_id = {c.campaign_id: c for c in campaigns}
        gap_codes: dict[str, set[str]] = defaultdict(set)
        for campaign_id, code in self.db.execute(
            select(CampaignCareGap.campaign_id, CampaignCareGap.care_gap_code).where(
                CampaignCareGap.campaign_id.in_(by_id)
            )
        ):
            gap_codes[campaign_id].add(code)
        rows = self.db.execute(
            select(CampaignMember, Patient)
            .join(Patient, Patient.patient_id == CampaignMember.patient_id)
            .where(
                CampaignMember.campaign_id.in_(by_id),
                CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
                CampaignMember.workflow_status == WorkflowStatus.OPEN,
            )
        ).all()
        member_ids = [m.campaign_member_id for m, _ in rows]
        patient_ids = {p.patient_id for _, p in rows}
        history: dict[str, list[OutreachAttempt]] = defaultdict(list)
        for attempt in self.db.scalars(
            select(OutreachAttempt)
            .where(OutreachAttempt.campaign_member_id.in_(member_ids))
            .order_by(OutreachAttempt.dialed_at)
        ):
            history[attempt.campaign_member_id].append(attempt)
        # A patient with an open callback is called at that time (firm), not planned again.
        with_callback = set(
            self.db.scalars(
                select(WorklistItem.campaign_member_id).where(
                    WorklistItem.campaign_member_id.in_(member_ids),
                    WorklistItem.item_type == WorklistItemType.CALLBACK,
                    WorklistItem.status != WorklistStatus.RESOLVED,
                )
            )
        )
        open_gaps: dict[str, list[PatientCareGap]] = defaultdict(list)
        for gap in self.db.scalars(
            select(PatientCareGap).where(
                PatientCareGap.patient_id.in_(patient_ids),
                PatientCareGap.status == CareGapStatus.OPEN,
            )
        ):
            open_gaps[gap.patient_id].append(gap)

        needs = []
        for member, patient in rows:
            campaign = by_id[member.campaign_id]
            if member.campaign_member_id in with_callback:
                continue
            gaps = [g for g in open_gaps[patient.patient_id] if g.care_gap_code in gap_codes[
                campaign.campaign_id]]
            if not gaps:
                continue  # nothing left to call about (e.g. booked through another campaign)
            attempts = history[member.campaign_member_id]
            if len(attempts) >= campaign.max_attempts:
                continue
            if attempts and _live(attempts[-1]):
                continue  # a call in progress holds its own slot
            earliest = max(self.now_slot, _day_start(campaign.start_date))
            if attempts:
                last = as_utc(attempts[-1].dialed_at)
                earliest = max(earliest, last + self.spacing)
                if attempts[-1].outcome_status is OutcomeStatus.VERIFICATION_FAILED:
                    earliest = max(earliest, last + self.lock)
            due = min((g.due_date for g in gaps if g.due_date), default=date.max)
            needs.append(
                Need(
                    campaign.campaign_id,
                    member.campaign_member_id,
                    PlannedKind.RETRY if attempts else PlannedKind.FIRST,
                    earliest,
                    _patient_window(patient),
                    (due, patient.patient_id),
                )
            )
        return needs

    def stand_ins(self, campaign: PlanCampaign, count: int) -> list[Need]:
        """The campaign being created: `count` patients not called yet, no hours of their own."""
        earliest = max(self.now_slot, _day_start(campaign.start_date))
        return [
            Need(
                campaign.campaign_id,
                None,
                PlannedKind.FIRST,
                earliest,
                WHOLE_DAY,
                (date.max, f"{i:06d}"),  # sorts with real patients' (due date, MRN)
            )
            for i in range(count)
        ]

    # ---- the plan ----------------------------------------------------------------------------

    def plan(
        self,
        campaigns: list[PlanCampaign],
        needs: list[Need],
        show_days: int = 14,
    ) -> CallPlan:
        by_id = {c.campaign_id: c for c in campaigns}
        last_end = max((c.end_date for c in campaigns), default=self.today)
        horizon_end = self.today + timedelta(days=HORIZON_DAYS - 1)
        plan_until = min(max(last_end, self.today), horizon_end)
        span = max(show_days, (plan_until - self.today).days + 1)
        span = min(span, HORIZON_DAYS)
        days = [self.today + timedelta(days=i) for i in range(span)]
        calendar = Calendar(self.db, self.today, days=span + 1)
        plan = CallPlan(self.now, self.today, days, by_id)
        plan.needs.update(n.campaign_id for n in needs)
        self._firm(plan, days)

        retries = sorted(
            (n for n in needs if n.kind is PlannedKind.RETRY), key=lambda n: (n.earliest, n.order)
        )
        firsts: dict[str, list[Need]] = defaultdict(list)
        for need in sorted(
            (n for n in needs if n.kind is PlannedKind.FIRST), key=lambda n: n.order
        ):
            firsts[need.campaign_id].append(need)
        placed: set[int] = set()

        for day in days:
            slots = call_slots(self.db, day)
            plan.slots_per_day[day] = len(slots)
            plan.past_slots[day] = sum(1 for s in slots if s < self.now_slot)
            reserve = math.ceil(len(slots) * RESERVE_SHARE)
            plan.reserve_per_day[day] = reserve
            if not slots or day > plan_until:
                continue
            active = [c for c in campaigns if c.start_date <= day <= c.end_date]
            agent = _Day(slots, calendar, self.now_slot)
            _DayPlan(plan, day, agent, active, firsts, placed).run(retries, reserve, plan_until)

        for need in needs:
            if id(need) in placed:
                continue
            c = by_id[need.campaign_id]
            if c.end_date > plan_until:
                plan.beyond_horizon[c.campaign_id] += 1
            else:
                plan.unplaced[c.campaign_id] += 1
        plan.calls.sort(key=lambda call: call.slot)
        return plan

    def _firm(self, plan: CallPlan, days: list[date]) -> None:
        """Calls made and callbacks booked, per day and campaign (they never move)."""
        begin, end = _day_start(days[0]), _day_start(days[-1] + timedelta(days=1))
        for moment, campaign_id in self.db.execute(
            select(OutreachAttempt.dialed_at, CampaignMember.campaign_id)
            .join(
                CampaignMember,
                CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
            )
            .where(OutreachAttempt.dialed_at >= begin, OutreachAttempt.dialed_at < end)
        ):
            plan.made.setdefault(_local(moment).date(), Counter())[campaign_id] += 1
        for moment, campaign_id in self.db.execute(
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
            plan.callbacks.setdefault(_local(moment).date(), Counter())[campaign_id] += 1


def _live(attempt: OutreachAttempt) -> bool:
    """A call still being made (a chat or browser call open now)."""
    return attempt.call_result is None and attempt.outcome_status is None


def _patient_window(patient: Patient) -> tuple[time, time]:
    if patient.calling_window_start is None or patient.calling_window_end is None:
        return WHOLE_DAY
    return patient.calling_window_start, patient.calling_window_end


# ---- what the rest of the app asks ------------------------------------------------------------


def agent_plan(db: Session, now: datetime, show_days: int = 14) -> CallPlan:
    """The plan every running campaign is following now."""
    planner = Planner(db, now)
    campaigns = planner.running()
    return planner.plan([PlanCampaign.of(c) for c in campaigns], planner.needs_of(campaigns),
                        show_days)


def campaign_plan(db: Session, campaign: Campaign, now: datetime, show_days: int = 14) -> CallPlan:
    """The plan as this campaign sees it. A campaign not running yet is planned as if it were
    approved now, next to the running ones (their real plan is not changed by it)."""
    planner = Planner(db, now)
    others = planner.running(ignore=frozenset({campaign.campaign_id}))
    plannable = (
        campaign.status is not CampaignStatus.COMPLETED and campaign.end_date >= planner.today
    )
    group = [*others, campaign] if plannable else others
    return planner.plan([PlanCampaign.of(c) for c in group], planner.needs_of(group), show_days)


def preview_plan(
    db: Session, campaign: PlanCampaign, patients: int, now: datetime, show_days: int = 14
) -> CallPlan:
    """The campaign form's preview: `patients` new patients, next to the running campaigns."""
    planner = Planner(db, now)
    others = planner.running(ignore=frozenset({campaign.campaign_id}))
    needs = [*planner.needs_of(others), *planner.stand_ins(campaign, patients)]
    return planner.plan([*(PlanCampaign.of(c) for c in others), campaign], needs, show_days)
