"""Builds the cohort: who is called and who is excluded, and why. Rules come from the pack.

The coordinator proposes which eligible patients a campaign calls (a checkbox per patient on
the campaign form); the Admin decides. Once the draft is submitted only the Admin may change
the list: tick or untick patients while reviewing it, add patients later (within the appointment
capacity) and remove patients from a campaign that is calling. The backend never trusts a
selection blindly: every chosen patient is checked again against the same rules.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp
from app.core.errors import ApiError
from app.outreach.campaigns import get_campaign, get_gap_codes
from app.outreach.enums import (
    AppointmentStatus,
    CampaignStatus,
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
    Patient,
    PatientCareGap,
    WorklistItem,
)
from app.outreach.pack import PackRules
from app.outreach.scenarios import assign_scenarios

ACTIVE_APPOINTMENT = (AppointmentStatus.PENDING, AppointmentStatus.BOOKED)
# Campaigns that are calling (or about to): a patient in one of them for a care gap is "already
# enrolled" and is not offered to a second campaign for the same care gap.
ENROLLING_STATUSES = (CampaignStatus.SUBMITTED, CampaignStatus.APPROVED, CampaignStatus.RUNNING)
NO_PATIENT_SELECTED = "Select at least one eligible patient before creating the campaign."
NOTHING_LEFT_SELECTED = (
    "None of the selected patients can be called for this campaign (they are no longer "
    "eligible or are already enrolled). Select at least one eligible patient."
)


def enrolled_elsewhere(
    db: Session, gap_codes: list[str], exclude_campaign_id: str | None = None
) -> dict[str, str]:
    """patient_id -> name of the active campaign that already calls them for one of these
    care gaps (eligible and not finished there)."""
    query = (
        select(CampaignMember.patient_id, Campaign.campaign_name)
        .join(Campaign, Campaign.campaign_id == CampaignMember.campaign_id)
        .join(CampaignCareGap, CampaignCareGap.campaign_id == Campaign.campaign_id)
        .where(
            Campaign.status.in_(ENROLLING_STATUSES),
            CampaignCareGap.care_gap_code.in_(gap_codes),
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            CampaignMember.workflow_status != WorkflowStatus.CLOSED,
        )
    )
    if exclude_campaign_id is not None:
        query = query.where(Campaign.campaign_id != exclude_campaign_id)
    return {patient_id: name for patient_id, name in db.execute(query)}


def exclusion_reason(patient: Patient, has_appointment: bool, rules: PackRules) -> str | None:
    if patient.contact_preference.value in rules.excluded_contact_preferences:
        return f"contact_preference_{patient.contact_preference.value}"
    if rules.exclude_existing_appointment and has_appointment:
        return "existing_appointment"
    return None


def _patients_with_target_gaps(
    db: Session, gap_codes: list[str], rules: PackRules
) -> list[Patient]:
    query = (
        select(Patient)
        .join(PatientCareGap, PatientCareGap.patient_id == Patient.patient_id)
        .where(
            PatientCareGap.care_gap_code.in_(gap_codes),
            PatientCareGap.status != CareGapStatus.CLOSED,
        )
        .distinct()
    )
    if rules.require_program_member:
        query = query.where(Patient.in_diabetes_program)
    return list(db.scalars(query))


def _patients_with_appointment(db: Session, gap_codes: list[str]) -> set[str]:
    query = (
        select(PatientCareGap.patient_id)
        .join(Appointment, Appointment.care_gap_id == PatientCareGap.care_gap_id)
        .where(
            PatientCareGap.care_gap_code.in_(gap_codes),
            Appointment.status.in_(ACTIVE_APPOINTMENT),
        )
    )
    return set(db.scalars(query))


def preview_members(
    db: Session,
    gap_codes: list[str],
    rules: PackRules,
    campaign_id: str | None = None,
) -> list[dict[str, object]]:
    """Who a campaign for these care gaps could call (and who not, and why), without saving
    anything: the checkbox list on the campaign form. Same rules as build_members.

    `selectable` is what a checkbox may be ticked for: eligible, and not already enrolled in
    another active campaign for the same care gap. With `campaign_id` (editing a draft, or adding
    patients later) that campaign's own members are not counted as "enrolled elsewhere", and
    `is_member` says who is already in it.
    """
    with_appointment = _patients_with_appointment(db, gap_codes)
    enrolled = enrolled_elsewhere(db, gap_codes, campaign_id)
    members: set[str] = set()
    if campaign_id is not None:
        members = set(
            db.scalars(
                select(CampaignMember.patient_id).where(
                    CampaignMember.campaign_id == campaign_id,
                    CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
                )
            )
        )
    rows = []
    for patient in _patients_with_target_gaps(db, gap_codes, rules):
        reason = exclusion_reason(patient, patient.patient_id in with_appointment, rules)
        enrolled_in = enrolled.get(patient.patient_id)
        rows.append(
            {
                "patient_id": patient.patient_id,
                "full_name": patient.full_name,
                "hospital": patient.hospital,
                "eligible": reason is None,
                "exclusion_reason": reason,
                "selectable": reason is None and enrolled_in is None,
                "enrolled_in": enrolled_in,
                "is_member": patient.patient_id in members,
            }
        )
    return sorted(rows, key=lambda row: str(row["patient_id"]))


# While the Admin reviews a campaign (before it calls anyone) the Admin may change its list.
REVIEW_STATUSES = frozenset(
    {CampaignStatus.DRAFT, CampaignStatus.SUBMITTED, CampaignStatus.APPROVED}
)
REMOVED_BY_ADMIN = "removed_by_admin"
REMOVED_CALLBACK_NOTE = "Patient removed from the campaign by the Admin: no callback needed"


@dataclass
class SelectionResult:
    """What happened to the patients a coordinator selected."""

    eligible: int = 0  # members the campaign will call
    excluded: int = 0  # patients the rules exclude (listed with their reason)
    selected: int = 0  # selected patients accepted this time
    rejected: list[dict[str, str]] = field(default_factory=list)  # {patient_id, reason}

    def counts(self) -> dict[str, int]:
        return {"eligible": self.eligible, "excluded": self.excluded}


def _rejection(patient_id: str, reason: str) -> dict[str, str]:
    return {"patient_id": patient_id, "reason": reason}


# A patient who passed every check but did not fit: the free appointment slots ran out first.
NO_FREE_SLOT = "no_free_slot"
NO_CAPACITY_MESSAGE = (
    "Additional patients cannot be added because no appointment slots are currently "
    "available for this care gap and campaign period."
)


def _within_capacity(
    accepted: list[str], rejected: list[dict[str, str]], capacity: int | None
) -> list[str]:
    """Keeps the first `capacity` accepted patients (in the order they were chosen) and records
    the rest as refused for lack of a slot. Nobody fits at all: 409, nothing is saved."""
    if capacity is None:
        return accepted
    if accepted and capacity <= 0:
        raise ApiError(409, "no_capacity", NO_CAPACITY_MESSAGE)
    rejected.extend(_rejection(patient_id, NO_FREE_SLOT) for patient_id in accepted[capacity:])
    return accepted[:capacity]


def validate_selection(
    db: Session,
    campaign_id: str | None,
    gap_codes: list[str],
    patient_ids: Iterable[str],
    rules: PackRules,
) -> tuple[list[str], list[dict[str, str]]]:
    """Checks each chosen patient again: they must have the care gap open, pass every rule and
    not be enrolled in another active campaign for it. Returns (accepted ids, rejections)."""
    wanted = list(dict.fromkeys(patient_ids))  # keeps the order, drops repeats
    rows = {
        str(row["patient_id"]): row
        for row in preview_members(db, gap_codes, rules, campaign_id)
    }
    accepted, rejected = [], []
    for patient_id in wanted:
        row = rows.get(patient_id)
        if row is None:
            rejected.append(_rejection(patient_id, "no_open_care_gap"))
        elif not row["eligible"]:
            rejected.append(_rejection(patient_id, str(row["exclusion_reason"])))
        elif row["enrolled_in"]:
            rejected.append(_rejection(patient_id, "already_enrolled"))
        else:
            accepted.append(patient_id)
    return accepted, rejected


def build_members(
    db: Session,
    actor_id: str,
    campaign_id: str,
    rules: PackRules,
    selected: Iterable[str] | None = None,
) -> dict[str, int]:
    """Builds (or rebuilds) a draft's member list. See build_selected_members for the list the
    coordinator chose; without a selection every eligible patient is a member."""
    return _build(db, actor_id, campaign_id, rules, selected).counts()


def build_selected_members(
    db: Session,
    actor_id: str,
    campaign_id: str,
    rules: PackRules,
    selected: Iterable[str],
    review: bool = False,
    capacity: int | None = None,
) -> SelectionResult:
    """The draft calls exactly the selected patients who pass the rules again. Patients the
    rules exclude stay listed as excluded (with the reason), so the coordinator sees why.

    `review`: the Admin changes the coordinator's proposed list before approving, so the list
    may also change while the campaign is submitted or approved (not yet calling).

    `capacity`: the free appointment slots for this campaign. With 30 patients chosen and 20
    slots, the first 20 are taken and the other 10 come back refused (`no_free_slot`). With no
    slot at all nothing is saved (409 no_capacity).

    At least one selected patient must be accepted, or nothing is saved (422).
    """
    chosen = list(selected)
    if not chosen:
        raise ApiError(422, "no_patients_selected", NO_PATIENT_SELECTED)
    result = _build(db, actor_id, campaign_id, rules, chosen, review, capacity)
    if result.selected == 0:
        raise ApiError(422, "no_patients_selected", NOTHING_LEFT_SELECTED)
    return result


def _build(
    db: Session,
    actor_id: str,
    campaign_id: str,
    rules: PackRules,
    selected: Iterable[str] | None,
    review: bool = False,
    capacity: int | None = None,
) -> SelectionResult:
    """Safe to run again: an existing member is re-evaluated, never duplicated.

    Only while the campaign is a draft, or (`review`, the Admin's own selection) until it
    starts calling: the list approved is the list that is called. Patients are added to a
    started campaign only through add_members, which checks the appointment capacity first.
    """
    campaign = get_campaign(db, campaign_id)
    allowed = REVIEW_STATUSES if review else {CampaignStatus.DRAFT}
    if campaign.status not in allowed:
        raise ApiError(
            409,
            "members_locked",
            "The member list is fixed once the campaign is submitted; "
            "an Admin can send it back to draft to change it",
        )

    gap_codes = get_gap_codes(db, campaign_id)
    with_appointment = _patients_with_appointment(db, gap_codes)
    existing = {
        member.patient_id: member
        for member in db.scalars(
            select(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
        )
    }
    chosen: set[str] | None = None
    result = SelectionResult()
    if selected is not None:
        accepted, result.rejected = validate_selection(
            db, campaign_id, gap_codes, selected, rules
        )
        chosen = set(_within_capacity(accepted, result.rejected, capacity))

    matched: set[str] = set()
    for patient in _patients_with_target_gaps(db, gap_codes, rules):
        reason = exclusion_reason(patient, patient.patient_id in with_appointment, rules)
        if reason is None and chosen is not None and patient.patient_id not in chosen:
            continue  # eligible but not selected: not in this campaign
        matched.add(patient.patient_id)
        member = existing.get(patient.patient_id)
        if member is None:
            member = CampaignMember(campaign_id=campaign_id, patient_id=patient.patient_id)
            db.add(member)
        member.eligibility_status = (
            EligibilityStatus.EXCLUDED if reason else EligibilityStatus.ELIGIBLE
        )
        member.member_status = reason or "not_contacted"
        stamp(member, actor_id)
        if reason:
            result.excluded += 1
        else:
            result.eligible += 1
    result.selected = result.eligible if chosen is not None else 0

    # Anyone no longer matching (their care gap closed, the campaign's care gaps changed, or
    # they were unselected) leaves the list. A draft has never been called, so these rows have
    # nothing attached.
    for patient_id, member in existing.items():
        if patient_id not in matched:
            db.delete(member)

    detail = str(result.counts())
    if chosen is not None:
        detail += f" selected={result.selected} rejected={len(result.rejected)}"
    log_audit(db, actor_id, "campaign.build_members", "campaign", campaign_id, detail)
    return result


def add_members(
    db: Session,
    actor_id: str,
    campaign_id: str,
    patient_ids: Iterable[str],
    rules: PackRules,
    remaining_capacity: int,
) -> SelectionResult:
    """Adds patients to a campaign that is a draft or already calling. The caller passes the
    appointment capacity as it is right now (rechecked on every request, never the number the
    screen showed): nobody is added when there is no room, and never more than the room left:
    the first patients that fit are added and the rest come back refused (`no_free_slot`).
    """
    campaign = get_campaign(db, campaign_id)
    if campaign.status is CampaignStatus.COMPLETED:
        raise ApiError(409, "campaign_completed", "A completed campaign takes no more patients")
    wanted = list(dict.fromkeys(patient_ids))
    if not wanted:
        raise ApiError(422, "no_patients_selected", "Select at least one patient to add.")
    if remaining_capacity <= 0:
        raise ApiError(409, "no_capacity", NO_CAPACITY_MESSAGE)
    gap_codes = get_gap_codes(db, campaign_id)
    accepted, rejected = validate_selection(db, campaign_id, gap_codes, wanted, rules)
    existing = {
        member.patient_id: member
        for member in db.scalars(
            select(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
        )
    }
    new = []
    for patient_id in accepted:
        member = existing.get(patient_id)
        if member is not None and member.eligibility_status is EligibilityStatus.ELIGIBLE:
            rejected.append(_rejection(patient_id, "already_member"))
        else:
            new.append(patient_id)
    new = _within_capacity(new, rejected, remaining_capacity)
    for patient_id in new:
        member = existing.get(patient_id)
        if member is None:
            member = CampaignMember(campaign_id=campaign_id, patient_id=patient_id)
            db.add(member)
        member.eligibility_status = EligibilityStatus.ELIGIBLE
        member.member_status = "not_contacted"
        member.workflow_status = WorkflowStatus.OPEN
        stamp(member, actor_id)
    result = SelectionResult(selected=len(new), rejected=rejected)
    db.flush()
    assign_scenarios(db, actor_id, campaign)  # an automated campaign's new patients get theirs
    log_audit(
        db,
        actor_id,
        "campaign.add_members",
        "campaign",
        campaign_id,
        f"added={len(new)} rejected={len(rejected)} capacity_before={remaining_capacity}",
    )
    return result


def remove_members(
    db: Session, actor_id: str, campaign_id: str, patient_ids: Iterable[str]
) -> int:
    """The Admin takes patients out of a campaign that is already calling. Each one moves to
    Excluded ("Removed by the Admin"), so the agent never calls them again and their open
    callbacks are cancelled; their calls and conversations stay on record. The campaign keeps at
    least one patient (422), like when it was created."""
    campaign = get_campaign(db, campaign_id)
    if campaign.status is CampaignStatus.COMPLETED:
        raise ApiError(409, "campaign_completed", "A completed campaign cannot be changed")
    wanted = set(patient_ids)
    if not wanted:
        raise ApiError(422, "no_patients_selected", "Select at least one patient to remove.")
    eligible = {
        member.patient_id: member
        for member in db.scalars(
            select(CampaignMember).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            )
        )
    }
    unknown = wanted - eligible.keys()
    if unknown:
        raise ApiError(
            422, "not_a_member", f"Not in this campaign: {', '.join(sorted(unknown))}"
        )
    if len(eligible) - len(wanted) < 1:
        raise ApiError(
            422,
            "last_patient",
            "A campaign must keep at least one patient. Complete the campaign instead.",
        )
    for patient_id in wanted:
        member = eligible[patient_id]
        member.eligibility_status = EligibilityStatus.EXCLUDED
        member.member_status = REMOVED_BY_ADMIN
        member.workflow_status = WorkflowStatus.CLOSED
        stamp(member, actor_id)
        callbacks = db.scalars(
            select(WorklistItem).where(
                WorklistItem.campaign_member_id == member.campaign_member_id,
                WorklistItem.item_type == WorklistItemType.CALLBACK,
                WorklistItem.status != WorklistStatus.RESOLVED,
            )
        )
        for item in callbacks:
            item.status = WorklistStatus.RESOLVED
            item.resolution_notes = REMOVED_CALLBACK_NOTE
            stamp(item, actor_id)
    log_audit(
        db,
        actor_id,
        "campaign.remove_members",
        "campaign",
        campaign_id,
        f"removed={len(wanted)} patients={','.join(sorted(wanted))}",
    )
    return len(wanted)
