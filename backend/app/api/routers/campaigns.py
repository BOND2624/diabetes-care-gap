from datetime import date, time

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.identity import Principal
from app.access.models import AppUser
from app.access.system_settings import list_settings
from app.api.dependencies import (
    AdminOnly,
    CanEditCampaigns,
    CanRunCampaigns,
    CanViewCampaigns,
    DbSession,
    Paging,
)
from app.api.schemas.campaigns import (
    AddMembersRequest,
    AddMembersResult,
    AddSlotsRequest,
    AddSlotsResult,
    BuildMembersResult,
    CallPlanOut,
    CampaignCapacityOut,
    CampaignCreate,
    CampaignOut,
    CampaignSavedOut,
    CampaignUpdate,
    EligiblePatientOut,
    MemberOut,
    MemberUpdate,
    RejectedPatientOut,
    RejectRequest,
    RemoveMembersResult,
    ReopenRequest,
    RunBatchResult,
    ScenarioOut,
    SelectionRequest,
    SendBackRequest,
    ServiceCapacityOut,
)
from app.api.schemas.common import Page
from app.conversation.worker import drain_queue
from app.core.database import utc_now
from app.core.errors import ApiError
from app.outreach import campaigns, clean, scenarios
from app.outreach.batches import queue_batch
from app.outreach.call_planner import PREVIEW_ID, PlanCampaign, campaign_plan, preview_plan
from app.outreach.eligibility import (
    SelectionResult,
    add_members,
    build_members,
    build_selected_members,
    preview_members,
    remove_members,
)
from app.outreach.enums import CampaignStatus, EligibilityStatus
from app.outreach.job_queue import get_job_queue
from app.outreach.models import Campaign, CampaignMember
from app.outreach.pack import load_pack
from app.outreach.scheduling import add_slots_in_range
from app.reporting.call_plan import campaign_view
from app.reporting.scheduling import bookable_window, campaign_capacity

router = APIRouter(tags=["campaigns"])


@router.get("/campaigns/{campaign_id}/capacity")
def get_capacity(campaign_id: str, db: DbSession, _: CanViewCampaigns) -> CampaignCapacityOut:
    """Patients still needing a visit against the free slots of the right kind (per service),
    and the room left for more patients (the Add Patients button)."""
    capacity = campaign_capacity(db, campaigns.get_campaign(db, campaign_id))
    return CampaignCapacityOut(
        can_schedule=capacity.can_schedule,
        eligible=capacity.eligible,
        needing_visit=capacity.needing_visit,
        available_slots=capacity.available_slots,
        schedulable=capacity.schedulable,
        remaining=capacity.remaining,
        remaining_capacity=capacity.remaining_capacity,
        total_slots=capacity.slots.total,
        booked_slots=capacity.slots.booked,
        reserved_slots=capacity.slots.reserved,
        services=[
            ServiceCapacityOut(
                service=row.service,
                label=row.label,
                needing=row.needing,
                free_slots=row.free_slots,
                needed_by_other_campaigns=row.needed_by_other_campaigns,
                available=row.available,
                schedulable=row.schedulable,
                shortfall=row.shortfall,
            )
            for row in capacity.services
        ],
        schedulable_member_ids=capacity.schedulable_member_ids,
        unscheduled_member_ids=capacity.unscheduled_member_ids,
    )


PLAN_DAYS = Query(14, ge=1, le=42)


@router.get("/campaigns/{campaign_id}/call-plan")
def get_call_plan(
    campaign_id: str, db: DbSession, _: CanViewCampaigns, days: int = PLAN_DAYS
) -> CallPlanOut:
    """The agent's calls for this campaign, day by day, next to the other running campaigns'
    (docs/agent-call-planner.md). A campaign not running yet is planned as if approved now."""
    campaign = campaigns.get_campaign(db, campaign_id)
    plan = campaign_plan(db, campaign, utc_now(), show_days=days)
    return CallPlanOut.model_validate(
        campaign_view(db, plan, campaign_id, days), from_attributes=True
    )


@router.get("/campaign-call-plan")
def preview_call_plan(
    db: DbSession,
    _: CanViewCampaigns,
    start_date: date,
    end_date: date,
    patients: int = Query(ge=0, le=10000),
    calling_window_start: time | None = None,
    calling_window_end: time | None = None,
    daily_call_limit: int | None = Query(None, ge=1, le=10000),
    max_attempts: int | None = Query(None, ge=1, le=10),
    campaign_id: str | None = None,
    days: int = PLAN_DAYS,
) -> CallPlanOut:
    """The campaign form's preview: how `patients` new patients would be called next to the
    running campaigns if the campaign were approved now. Nothing is saved. `campaign_id`: the
    draft being edited, left out of the others."""
    if end_date < start_date:
        raise ApiError(422, "invalid_dates", "The end date must be on or after the start date")
    settings = list_settings(db)
    start = calling_window_start or time.fromisoformat(settings["calling_window_start"])
    end = calling_window_end or time.fromisoformat(settings["calling_window_end"])
    if end <= start:
        raise ApiError(422, "invalid_calling_window", "The calling window must end after it starts")
    campaign = PlanCampaign(
        campaign_id or PREVIEW_ID,
        start_date,
        end_date,
        start,
        end,
        daily_call_limit or int(settings["daily_call_limit"]),
        max_attempts or int(settings["max_attempts"]),
    )
    plan = preview_plan(db, campaign, patients, utc_now(), show_days=days)
    return CallPlanOut.model_validate(
        campaign_view(db, plan, campaign.campaign_id, days), from_attributes=True
    )


@router.post("/campaigns/{campaign_id}/add-slots", status_code=201)
def add_slots(
    campaign_id: str, body: AddSlotsRequest, db: DbSession, admin: AdminOnly
) -> AddSlotsResult:
    """Opens `count` more slots of one service in the campaign's remaining days (Admin only)."""
    campaign = campaigns.get_campaign(db, campaign_id)
    if bookable_window(campaign) is None:
        raise ApiError(409, "campaign_dates_passed", "The campaign has no days left to schedule")
    if body.service not in load_pack().services:
        raise ApiError(422, "unknown_service", "There is no such service")
    added = add_slots_in_range(
        db,
        admin.user_id,
        campaign.start_date,
        campaign.end_date,
        body.count,
        campaign_id,
        body.service,
    )
    return AddSlotsResult(added=added)


def _present(db: Session, campaign: Campaign) -> CampaignOut:
    return CampaignOut(
        campaign_id=campaign.campaign_id,
        campaign_name=campaign.campaign_name,
        description=campaign.description or "",
        start_date=campaign.start_date,
        end_date=campaign.end_date,
        calling_window_start=campaign.calling_window_start,
        calling_window_end=campaign.calling_window_end,
        max_attempts=campaign.max_attempts,
        daily_call_limit=campaign.daily_call_limit,
        status=campaign.status,
        mode=campaign.mode,
        created_by=campaign.created_by,
        approved_by=campaign.approved_by,
        gap_codes=campaigns.get_gap_codes(db, campaign.campaign_id),
        created_by_name=_user_name(db, campaign.created_by),
        approved_by_name=_user_name(db, campaign.approved_by),
        send_back_reason=campaigns.send_back_reason(db, campaign),
    )


def _user_name(db: Session, user_id: str | None) -> str | None:
    user = db.get(AppUser, user_id) if user_id else None
    return user.full_name if user else None


@router.get("/campaigns")
def list_campaigns(db: DbSession, _: CanViewCampaigns, paging: Paging) -> Page[CampaignOut]:
    total = db.scalar(select(func.count()).select_from(Campaign)) or 0
    rows = db.scalars(
        select(Campaign)
        .order_by(Campaign.updated_at.desc())
        .offset((paging.page - 1) * paging.page_size)
        .limit(paging.page_size)
    ).all()
    items = [_present(db, row) for row in rows]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/campaign-eligibility")
def preview_eligibility(
    care_gap_code: str, db: DbSession, _: CanEditCampaigns, campaign_id: str | None = None
) -> list[EligiblePatientOut]:
    """The patients a campaign for this care gap could call, and who is excluded and why, for
    the checkbox list on the campaign form (nothing is saved). With `campaign_id` (editing a
    draft) that campaign's members are marked and not counted as enrolled elsewhere."""
    rows = preview_members(db, [care_gap_code], load_pack().rules, campaign_id)
    return [EligiblePatientOut(**row) for row in rows]


def _selection_capacity(db: Session, campaign: Campaign) -> int:
    """How many patients the campaign's list may hold: the free appointment slots for its care
    gap in its dates, minus what other approved or running campaigns already need (the number
    the form's Schedule availability box shows). Checked on the server on every save."""
    capacity = campaign_capacity(db, campaign)
    return capacity.available_slots if capacity.can_schedule else 0


def _saved(db: Session, campaign: Campaign, result: SelectionResult) -> CampaignSavedOut:
    return CampaignSavedOut(
        **_present(db, campaign).model_dump(),
        selected_count=result.selected,
        rejected_count=len(result.rejected),
        rejected=[RejectedPatientOut(**row) for row in result.rejected],
    )


@router.post("/campaigns", status_code=201)
def create_campaign(
    body: CampaignCreate, db: DbSession, principal: CanEditCampaigns
) -> CampaignSavedOut:
    """Creates the draft with the selected patients (at least one). Each selected patient is
    checked again; the answer says how many were taken and which were refused, and why.
    Never more patients than free appointment slots: with 30 chosen and 20 slots the first 20
    are taken and the other 10 are refused (`no_free_slot`)."""
    if body.end_date < body.start_date:
        raise ApiError(422, "invalid_dates", "End date is before the start date")
    values = body.model_dump()
    patient_ids = values.pop("patient_ids")
    # The campaign's own checks (care gap, dates, calling window) answer first; then the
    # selection. Any refusal rolls the whole request back, so nothing is saved.
    campaign = campaigns.create_campaign(db, principal.user_id, **values)
    db.flush()
    result = build_selected_members(
        db,
        principal.user_id,
        campaign.campaign_id,
        load_pack().rules,
        patient_ids,
        capacity=_selection_capacity(db, campaign),
    )
    return _saved(db, campaign, result)


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, db: DbSession, _: CanViewCampaigns) -> CampaignOut:
    return _present(db, campaigns.get_campaign(db, campaign_id))


@router.patch("/campaigns/{campaign_id}")
def update_campaign(
    campaign_id: str, body: CampaignUpdate, db: DbSession, principal: CanEditCampaigns
) -> CampaignSavedOut:
    """Edits a draft and builds its member list again from the selection (the new one, or the
    patients already chosen), so it always matches the care gap and still has a patient."""
    values = body.model_dump(exclude_unset=True)
    patient_ids = values.pop("patient_ids", None)
    old_gaps = set(campaigns.get_gap_codes(db, campaign_id))
    kept = list(
        db.scalars(
            select(CampaignMember.patient_id).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            )
        )
    )
    # The draft's own checks answer first; any refusal below rolls the whole edit back.
    campaign = campaigns.update_draft(db, principal.user_id, campaign_id, values)
    db.flush()
    if patient_ids is None:
        if set(campaigns.get_gap_codes(db, campaign_id)) != old_gaps:
            raise ApiError(
                422, "no_patients_selected",
                "The care gap changed: select the eligible patients for the new care gap.",
            )
        patient_ids = kept
    result = build_selected_members(
        db,
        principal.user_id,
        campaign_id,
        load_pack().rules,
        patient_ids,
        capacity=_selection_capacity(db, campaign),
    )
    return _saved(db, campaign, result)


@router.get("/campaigns/{campaign_id}/candidates")
def list_candidates(
    campaign_id: str, db: DbSession, _: CanEditCampaigns
) -> list[EligiblePatientOut]:
    """Patients who could still be added to this campaign (Add Patients): those with its care
    gap open, with `selectable` false for anyone excluded or enrolled elsewhere, and members
    marked."""
    campaign = campaigns.get_campaign(db, campaign_id)
    gap_codes = campaigns.get_gap_codes(db, campaign.campaign_id)
    rows = preview_members(db, gap_codes, load_pack().rules, campaign_id)
    return [EligiblePatientOut(**row) for row in rows]


@router.put("/campaigns/{campaign_id}/selection")
def set_selection(
    campaign_id: str, body: SelectionRequest, db: DbSession, admin: AdminOnly
) -> CampaignSavedOut:
    """Admin only: while reviewing a campaign (draft, submitted or approved: before it calls
    anyone) the Admin ticks and unticks patients. The coordinator's list is a proposal; this is
    the list that is called. Each patient is checked again; at least one must remain (422).
    Never more patients than free appointment slots (the rest are refused, `no_free_slot`)."""
    campaign = campaigns.get_campaign(db, campaign_id)
    result = build_selected_members(
        db,
        admin.user_id,
        campaign_id,
        load_pack().rules,
        body.patient_ids,
        review=True,
        capacity=_selection_capacity(db, campaign),
    )
    return _saved(db, campaign, result)


@router.post("/campaigns/{campaign_id}/members/remove")
def remove_campaign_members(
    campaign_id: str, body: AddMembersRequest, db: DbSession, admin: AdminOnly
) -> RemoveMembersResult:
    """Admin only: takes patients out of a running campaign (they move to Excluded, are never
    called again and their open callbacks are cancelled). At least one patient must remain."""
    return RemoveMembersResult(
        removed=remove_members(db, admin.user_id, campaign_id, body.patient_ids)
    )


@router.post("/campaigns/{campaign_id}/members")
def add_campaign_members(
    campaign_id: str, body: AddMembersRequest, db: DbSession, principal: AdminOnly
) -> AddMembersResult:
    """Admin only: adds patients while there is appointment capacity. The capacity is checked
    again here (another booking may have taken a slot since the screen loaded): nobody is added
    when it is zero (409 no_capacity), and never more than it allows: the first patients that
    fit are added and the rest come back in `rejected` (`no_free_slot`)."""
    campaign = campaigns.get_campaign(db, campaign_id)
    room = campaign_capacity(db, campaign).remaining_capacity
    result = add_members(
        db, principal.user_id, campaign_id, body.patient_ids, load_pack().rules, room
    )
    db.flush()
    return AddMembersResult(
        added=result.selected,
        rejected=[RejectedPatientOut(**row) for row in result.rejected],
        remaining_capacity=campaign_capacity(db, campaign).remaining_capacity,
    )


def _move(db: Session, principal: Principal, campaign_id: str, target: CampaignStatus) -> Campaign:
    return campaigns.change_status(db, principal.user_id, campaign_id, target)


@router.post("/campaigns/{campaign_id}/submit")
def submit(campaign_id: str, db: DbSession, principal: CanEditCampaigns) -> CampaignOut:
    return _present(db, _move(db, principal, campaign_id, CampaignStatus.SUBMITTED))


@router.post("/campaigns/{campaign_id}/approve")
def approve(campaign_id: str, db: DbSession, admin: AdminOnly) -> CampaignOut:
    return _present(db, _move(db, admin, campaign_id, CampaignStatus.APPROVED))


@router.post("/campaigns/{campaign_id}/approve-and-start")
def approve_and_start(campaign_id: str, db: DbSession, admin: AdminOnly) -> CampaignOut:
    """Admin: approve a draft, which starts it (Draft -> Running)."""
    return _present(db, campaigns.approve_and_start(db, admin.user_id, campaign_id))


@router.delete("/campaigns/{campaign_id}")
def delete_campaign(campaign_id: str, db: DbSession, admin: AdminOnly) -> dict[str, int]:
    """Admin only: deletes the campaign and everything it produced (patients list, calls,
    Worklist items, appointments; their slots are freed). Patients and slots stay. Refused (409)
    while one of its calls is in progress."""
    return clean.delete_campaign(db, admin.user_id, campaign_id)


@router.post("/campaigns/{campaign_id}/reject")
def reject(campaign_id: str, body: RejectRequest, db: DbSession, admin: AdminOnly) -> CampaignOut:
    """Admin: reject a draft with a reason; it stays a draft for the coordinator to fix."""
    return _present(db, campaigns.reject(db, admin.user_id, campaign_id, body.reason))


@router.post("/campaigns/{campaign_id}/send-back")
def send_back(
    campaign_id: str, body: SendBackRequest, db: DbSession, admin: AdminOnly
) -> CampaignOut:
    return _present(db, campaigns.send_back(db, admin.user_id, campaign_id, body.reason))


@router.post("/campaigns/{campaign_id}/reopen")
def reopen(campaign_id: str, body: ReopenRequest, db: DbSession, admin: AdminOnly) -> CampaignOut:
    """Admin: a completed campaign back to running while its dates last (reason is audited)."""
    return _present(db, campaigns.reopen(db, admin.user_id, campaign_id, body.reason))


@router.post("/campaigns/{campaign_id}/start")
def start(campaign_id: str, db: DbSession, principal: CanRunCampaigns) -> CampaignOut:
    return _present(db, _move(db, principal, campaign_id, CampaignStatus.RUNNING))


@router.post("/campaigns/{campaign_id}/complete")
def complete(campaign_id: str, db: DbSession, principal: CanRunCampaigns) -> CampaignOut:
    return _present(db, _move(db, principal, campaign_id, CampaignStatus.COMPLETED))


@router.post("/campaigns/{campaign_id}/build-members")
def build_campaign_members(
    campaign_id: str, db: DbSession, principal: CanRunCampaigns
) -> BuildMembersResult:
    counts = build_members(db, principal.user_id, campaign_id, load_pack().rules)
    return BuildMembersResult(**counts)


@router.get("/campaigns/{campaign_id}/members")
def list_members(campaign_id: str, db: DbSession, _: CanViewCampaigns) -> list[MemberOut]:
    return [MemberOut.model_validate(row) for row in campaigns.list_members(db, campaign_id)]


@router.patch("/campaign-members/{member_id}")
def update_member(
    member_id: str, body: MemberUpdate, db: DbSession, principal: CanRunCampaigns
) -> MemberOut:
    if body.workflow_status is None and body.scenario is None:
        raise ApiError(422, "nothing_to_change", "Send a workflow status or a scenario")
    member = None
    if body.scenario is not None:
        member = scenarios.set_scenario(db, principal.user_id, member_id, body.scenario)
    if body.workflow_status is not None:
        member = campaigns.set_member_workflow(
            db, principal.user_id, member_id, body.workflow_status
        )
    return MemberOut.model_validate(member)


@router.get("/campaign-scenarios")
def list_scenarios(_: CanViewCampaigns) -> list[ScenarioOut]:
    """What a simulated patient can do in an automated campaign, with the mix's weights."""
    return [
        ScenarioOut(scenario=info.scenario.value, label=info.label,
                    description=info.description, weight=info.weight)
        for info in scenarios.CATALOGUE
    ]


@router.post("/campaigns/{campaign_id}/run-batch")
def run_batch(campaign_id: str, db: DbSession, principal: CanRunCampaigns) -> RunBatchResult:
    queue = get_job_queue()
    result = queue_batch(db, queue, campaign_id)
    processed = drain_queue(db, queue, load_pack())
    return RunBatchResult(queued=result["queued"], skipped=result["skipped"], processed=processed)
