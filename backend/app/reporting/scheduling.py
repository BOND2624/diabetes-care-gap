"""Schedule availability: who still needs a visit, the free slots that fit them, suggestions.

Read-only. A slot fits a patient when it is free, from tomorrow on, inside the campaign's dates,
and at a clinic that offers the service their care gap needs (for now one clinic, Northside
Primary Care, offers every visit). These are the same rules the voice agent offers slots by, so the
panel and the calls agree.

A patient still needs a visit when they are eligible, their outreach is not closed (not
refused, not finished) and a care gap the campaign targets is still open (not already booked).
Campaigns that are approved or running at the same time draw on the same slots, so each count
leaves room for what the others need. Patients are taken in MRN order, so the same patients
stay "schedulable" between page loads.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.outreach.appointments import first_bookable_day
from app.outreach.campaigns import get_gap_codes
from app.outreach.enums import (
    CampaignStatus,
    CareGapStatus,
    EligibilityStatus,
    SlotStatus,
    WorkflowStatus,
    WorklistStatus,
)
from app.outreach.models import (
    AppointmentSlot,
    Campaign,
    CampaignCareGap,
    CampaignMember,
    CareGapType,
    PatientCareGap,
    WorklistItem,
)
from app.outreach.pack import load_pack

SHARING_STATUSES = (CampaignStatus.APPROVED, CampaignStatus.RUNNING)
Window = tuple[date, date]


def free_slots(
    db: Session,
    from_date: date | None = None,
    to_date: date | None = None,
    service: str | None = None,
) -> Sequence[AppointmentSlot]:
    """Available slots from tomorrow (or `from_date`, if later) up to `to_date`, soonest first."""
    start = max(from_date, first_bookable_day()) if from_date else first_bookable_day()
    if to_date is not None and to_date < start:
        return []
    query = select(AppointmentSlot).where(
        AppointmentSlot.slot_status == SlotStatus.AVAILABLE,
        AppointmentSlot.appointment_date >= start,
    )
    if to_date is not None:
        query = query.where(AppointmentSlot.appointment_date <= to_date)
    if service is not None:
        query = query.where(AppointmentSlot.service == service)
    return db.scalars(
        query.order_by(
            AppointmentSlot.appointment_date, AppointmentSlot.start_time, AppointmentSlot.slot_id
        )
    ).all()


def bookable_window(campaign: Campaign) -> Window | None:
    """The days visits can still be offered for this campaign; None once it is over."""
    if campaign.status is CampaignStatus.COMPLETED:
        return None
    start = max(campaign.start_date, first_bookable_day())
    return (start, campaign.end_date) if start <= campaign.end_date else None


def _overlap(first: Window, second: Window) -> Window | None:
    start, end = max(first[0], second[0]), min(first[1], second[1])
    return (start, end) if start <= end else None


def _target_key(due_date: date | None, code: str) -> tuple[bool, date, str]:
    """Most overdue first, gaps without a date last: the gap the call will be about."""
    return (due_date is None, due_date or date.min, code)


def members_needing_a_visit(db: Session, campaign: Campaign) -> list[tuple[str, str]]:
    """(campaign_member_id, service) for each member who still needs a visit, in MRN order.

    The service is the one for the care gap the call will target: the most overdue open gap
    the campaign covers.
    """
    rows = db.execute(
        select(
            CampaignMember.campaign_member_id,
            CampaignMember.patient_id,
            PatientCareGap.care_gap_code,
            PatientCareGap.due_date,
            CareGapType.service,
        )
        .join(PatientCareGap, PatientCareGap.patient_id == CampaignMember.patient_id)
        .join(CareGapType, CareGapType.care_gap_code == PatientCareGap.care_gap_code)
        .where(
            CampaignMember.campaign_id == campaign.campaign_id,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            CampaignMember.workflow_status != WorkflowStatus.CLOSED,
            PatientCareGap.care_gap_code.in_(get_gap_codes(db, campaign.campaign_id)),
            PatientCareGap.status == CareGapStatus.OPEN,
        )
    ).all()
    best: dict[str, tuple[tuple[bool, date, str], str, str]] = {}
    for member_id, patient_id, code, due_date, service in rows:
        key = _target_key(due_date, code)
        if member_id not in best or key < best[member_id][0]:
            best[member_id] = (key, patient_id, service)
    ordered = sorted(best.items(), key=lambda item: item[1][1])
    return [(member_id, service) for member_id, (_, _, service) in ordered]


@dataclass
class ServiceCapacity:
    service: str
    label: str
    needing: int  # patients of this campaign still to be booked for this service
    free_slots: int  # free slots of this service inside the campaign's bookable days
    needed_by_other_campaigns: int  # of those free slots, what other active campaigns need

    @property
    def available(self) -> int:
        return max(0, self.free_slots - self.needed_by_other_campaigns)

    @property
    def schedulable(self) -> int:
        return min(self.needing, self.available)

    @property
    def shortfall(self) -> int:
        return self.needing - self.schedulable


@dataclass(frozen=True)
class SlotCounts:
    """Every slot of the campaign's kind of visit in its remaining days, by state."""

    total: int = 0
    booked: int = 0  # confirmed appointments
    reserved: int = 0  # held for a few minutes while someone confirms
    free: int = 0


@dataclass
class CampaignCapacity:
    can_schedule: bool  # False once the campaign is completed or its dates have passed
    eligible: int
    needing_visit: int
    services: list[ServiceCapacity] = field(default_factory=list)
    schedulable_member_ids: list[str] = field(default_factory=list)
    unscheduled_member_ids: list[str] = field(default_factory=list)  # need a visit, no slot
    slots: SlotCounts = field(default_factory=SlotCounts)

    @property
    def available_slots(self) -> int:
        return sum(service.available for service in self.services)

    @property
    def schedulable(self) -> int:
        return sum(service.schedulable for service in self.services)

    @property
    def remaining(self) -> int:
        """Patients still needing a visit with no slot for them: what the screen warns about."""
        return sum(service.shortfall for service in self.services)

    @property
    def remaining_capacity(self) -> int:
        """How many more patients the campaign can take: the free slots of its kind of visit
        (total minus booked minus held, minus what other campaigns need) that its own patients
        still waiting for a visit do not already need. 0 once the campaign is over."""
        if not self.can_schedule:
            return 0
        return sum(max(0, service.available - service.needing) for service in self.services)


def slot_counts(db: Session, window: Window, services: set[str]) -> SlotCounts:
    """Total, booked, held and free slots of these services in the window (from tomorrow)."""
    if not services:
        return SlotCounts()
    start = max(window[0], first_bookable_day())
    if start > window[1]:
        return SlotCounts()
    rows = db.execute(
        select(AppointmentSlot.slot_status, func.count())
        .where(
            AppointmentSlot.service.in_(services),
            AppointmentSlot.appointment_date >= start,
            AppointmentSlot.appointment_date <= window[1],
        )
        .group_by(AppointmentSlot.slot_status)
    ).all()
    by_status = {status: count for status, count in rows}
    booked = by_status.get(SlotStatus.BOOKED, 0)
    reserved = by_status.get(SlotStatus.RESERVED, 0)
    free = by_status.get(SlotStatus.AVAILABLE, 0)
    return SlotCounts(total=booked + reserved + free, booked=booked, reserved=reserved, free=free)


def _eligible_count(db: Session, campaign: Campaign) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(CampaignMember)
            .where(
                CampaignMember.campaign_id == campaign.campaign_id,
                CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            )
        )
        or 0
    )


def _campaign_services(db: Session, campaign: Campaign) -> set[str]:
    """The services the campaign's care gaps need, listed even before anyone needs them."""
    return set(
        db.scalars(
            select(CareGapType.service)
            .join(CampaignCareGap, CampaignCareGap.care_gap_code == CareGapType.care_gap_code)
            .where(CampaignCareGap.campaign_id == campaign.campaign_id)
        )
    )


def _needed_by_others(
    db: Session, exclude_campaign_id: str | None, window: Window
) -> list[tuple[Window, dict[str, int]]]:
    """For each other approved or running campaign that overlaps: the shared days and how many
    of its patients still need each service."""
    query = select(Campaign).where(Campaign.status.in_(SHARING_STATUSES))
    if exclude_campaign_id is not None:
        query = query.where(Campaign.campaign_id != exclude_campaign_id)
    others = db.scalars(query).all()
    claims = []
    for other in others:
        other_window = bookable_window(other)
        shared = _overlap(window, other_window) if other_window else None
        if shared is None:
            continue
        needs: dict[str, int] = {}
        for _, service in members_needing_a_visit(db, other):
            needs[service] = needs.get(service, 0) + 1
        claims.append((shared, needs))
    return claims


def _claimed(db: Session, claims: list[tuple[Window, dict[str, int]]], service: str) -> int:
    """Another campaign can use at most the free slots on the days both campaigns share."""
    return sum(
        min(needs.get(service, 0), len(free_slots(db, *shared, service=service)))
        for shared, needs in claims
    )


@dataclass(frozen=True)
class PlannedCapacity:
    """For a campaign still being planned (the New campaign form): the free slots of its
    services in its dates, and how many of them running or approved campaigns already need."""

    free_slots: int
    needed_by_other_campaigns: int

    @property
    def available(self) -> int:
        return max(0, self.free_slots - self.needed_by_other_campaigns)


def planned_capacity(
    db: Session, from_date: date, to_date: date, services: set[str]
) -> PlannedCapacity:
    """The same count the campaign page will show once the campaign exists: free slots from
    tomorrow, inside the dates, at the right clinics, minus what other campaigns need."""
    start = max(from_date, first_bookable_day())
    if start > to_date:
        return PlannedCapacity(0, 0)
    claims = _needed_by_others(db, None, (start, to_date))
    free = sum(len(free_slots(db, start, to_date, service)) for service in services)
    claimed = sum(_claimed(db, claims, service) for service in services)
    return PlannedCapacity(free, min(free, claimed))


def campaign_capacity(db: Session, campaign: Campaign) -> CampaignCapacity:
    needing = members_needing_a_visit(db, campaign)
    eligible = _eligible_count(db, campaign)
    window = bookable_window(campaign)
    if window is None:
        # Over: nothing more will be booked, so there is nothing to warn about.
        return CampaignCapacity(can_schedule=False, eligible=eligible, needing_visit=len(needing))

    by_service: dict[str, list[str]] = {service: [] for service in _campaign_services(db, campaign)}
    for member_id, service in needing:
        by_service.setdefault(service, []).append(member_id)
    claims = _needed_by_others(db, campaign.campaign_id, window)
    labels = load_pack().services

    capacity = CampaignCapacity(
        can_schedule=True,
        eligible=eligible,
        needing_visit=len(needing),
        slots=slot_counts(db, window, set(by_service)),
    )
    for service in sorted(by_service):
        claimed = _claimed(db, claims, service)
        row = ServiceCapacity(
            service=service,
            label=labels.get(service, service),
            needing=len(by_service[service]),
            free_slots=len(free_slots(db, *window, service=service)),
            needed_by_other_campaigns=claimed,
        )
        capacity.services.append(row)
        capacity.schedulable_member_ids.extend(by_service[service][: row.schedulable])
        capacity.unscheduled_member_ids.extend(by_service[service][row.schedulable :])
    return capacity


@dataclass(frozen=True)
class SlotSuggestion:
    care_gap_code: str | None
    slot: AppointmentSlot | None


def _target_gap_codes(db: Session, member_ids: set[str]) -> dict[str, tuple[str, str]]:
    """campaign_member_id -> (care gap code, service) of the gap a person would book next."""
    rows = db.execute(
        select(
            CampaignMember.campaign_member_id,
            PatientCareGap.care_gap_code,
            PatientCareGap.due_date,
            CareGapType.service,
        )
        .join(PatientCareGap, PatientCareGap.patient_id == CampaignMember.patient_id)
        .join(
            CampaignCareGap,
            (CampaignCareGap.campaign_id == CampaignMember.campaign_id)
            & (CampaignCareGap.care_gap_code == PatientCareGap.care_gap_code),
        )
        .join(CareGapType, CareGapType.care_gap_code == PatientCareGap.care_gap_code)
        .where(
            CampaignMember.campaign_member_id.in_(member_ids),
            PatientCareGap.status == CareGapStatus.OPEN,
        )
    ).all()
    best: dict[str, tuple[tuple[bool, date, str], str, str]] = {}
    for member_id, code, due_date, service in rows:
        key = _target_key(due_date, code)
        if member_id not in best or key < best[member_id][0]:
            best[member_id] = (key, code, service)
    return {member_id: (code, service) for member_id, (_, code, service) in best.items()}


def worklist_suggestions(db: Session, items: Sequence[WorklistItem]) -> dict[str, SlotSuggestion]:
    """For each unresolved item: the care gap to close and a free slot of the right service,
    each slot suggested once."""
    open_items = [item for item in items if item.status is not WorklistStatus.RESOLVED]
    if not open_items:
        return {}
    targets = _target_gap_codes(db, {item.campaign_member_id for item in open_items})
    pools: dict[str, Iterator[AppointmentSlot]] = {}
    suggestions = {}
    for item in open_items:
        target = targets.get(item.campaign_member_id)
        if target is None:
            suggestions[item.worklist_item_id] = SlotSuggestion(None, None)
            continue
        code, service = target
        if service not in pools:
            pools[service] = iter(free_slots(db, service=service))
        suggestions[item.worklist_item_id] = SlotSuggestion(code, next(pools[service], None))
    return suggestions
