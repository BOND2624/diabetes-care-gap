from datetime import date, datetime, time

from pydantic import BaseModel, Field

from app.api.schemas.common import OrmModel
from app.outreach.enums import CampaignMode, CampaignStatus, EligibilityStatus, WorkflowStatus


class CampaignOut(BaseModel):
    campaign_id: str
    campaign_name: str
    description: str = ""
    start_date: date
    end_date: date
    calling_window_start: time
    calling_window_end: time
    max_attempts: int
    daily_call_limit: int
    status: CampaignStatus
    # normal: calls as usual; automated: the agent talks to simulated patients on its own
    mode: CampaignMode = CampaignMode.NORMAL
    created_by: str
    approved_by: str | None
    gap_codes: list[str]
    created_by_name: str | None = None
    approved_by_name: str | None = None
    send_back_reason: str | None = None  # set while a sent-back draft awaits resubmission


class RejectedPatientOut(BaseModel):
    patient_id: str  # the MRN
    reason: str  # e.g. contact_preference_mail, already_enrolled, no_open_care_gap, already_member


class CampaignCreate(BaseModel):
    campaign_name: str = Field(min_length=1)
    description: str = Field(default="", max_length=1000)
    start_date: date
    end_date: date
    gap_codes: list[str]
    calling_window_start: time | None = None
    calling_window_end: time | None = None
    max_attempts: int | None = Field(default=None, ge=1)
    daily_call_limit: int | None = Field(default=None, ge=1)
    mode: CampaignMode = CampaignMode.NORMAL
    # The eligible patients ticked on the form (MRNs). At least one is required; each is
    # checked again on the server.
    patient_ids: list[str] = Field(default_factory=list)


class CampaignUpdate(BaseModel):
    campaign_name: str | None = None
    description: str | None = Field(default=None, max_length=1000)
    start_date: date | None = None
    end_date: date | None = None
    gap_codes: list[str] | None = None
    calling_window_start: time | None = None
    calling_window_end: time | None = None
    max_attempts: int | None = Field(default=None, ge=1)
    daily_call_limit: int | None = Field(default=None, ge=1)
    mode: CampaignMode | None = None
    # The new selection. Leave it out to keep the patients already chosen (required when the
    # care gap changes, since the old choice was for another care gap).
    patient_ids: list[str] | None = None


class CampaignSavedOut(CampaignOut):
    """The saved campaign and what happened to the selected patients."""

    selected_count: int = 0  # selected patients the campaign will call
    rejected_count: int = 0  # selected patients refused on the server's re-check
    rejected: list[RejectedPatientOut] = []


class AddMembersRequest(BaseModel):
    patient_ids: list[str] = Field(min_length=1, max_length=500)


class SelectionRequest(BaseModel):
    """The Admin's selection while reviewing a campaign: exactly these patients are called."""

    patient_ids: list[str] = Field(max_length=500)  # empty answers 422 no_patients_selected


class RemoveMembersResult(BaseModel):
    removed: int


class AddMembersResult(BaseModel):
    added: int
    rejected: list[RejectedPatientOut]
    remaining_capacity: int  # after this addition


class BuildMembersResult(BaseModel):
    eligible: int
    excluded: int


class MemberOut(OrmModel):
    campaign_member_id: str
    campaign_id: str
    patient_id: str
    eligibility_status: EligibilityStatus
    member_status: str
    workflow_status: WorkflowStatus
    scenario: str | None = None  # automated campaigns: what the simulated patient does


class MemberUpdate(BaseModel):
    """Pause or resume calls, or (automated campaigns) change the simulated patient's scenario."""

    workflow_status: WorkflowStatus | None = None
    scenario: str | None = None


class ScenarioOut(BaseModel):
    scenario: str
    label: str
    description: str
    weight: float


class ServiceCapacityOut(BaseModel):
    """One kind of visit (e.g. eye clinic): who needs it and the free slots that fit."""

    service: str
    label: str
    needing: int  # this campaign's patients still to be booked for this service
    free_slots: int  # free slots of this service in the campaign's remaining days
    needed_by_other_campaigns: int  # of those, what other approved/running campaigns need
    available: int  # free_slots minus what the other campaigns need
    schedulable: int
    shortfall: int  # patients of this service with no slot for them


class CampaignCapacityOut(BaseModel):
    """Patients who still need a visit against the free slots that fit them.

    Counts only patients still to be booked (not booked, refused or finished), per service, in
    the campaign's remaining days from tomorrow, after what other active campaigns need.
    """

    can_schedule: bool  # false once the campaign is completed or its dates have passed
    eligible: int
    needing_visit: int
    available_slots: int
    schedulable: int
    remaining: int  # patients needing a visit with no slot for them (sum of shortfalls)
    # Room for more patients (the Add Patients button): free slots of the campaign's kind of
    # visit in its remaining days, after other campaigns and its own waiting patients.
    remaining_capacity: int = 0
    total_slots: int = 0  # every slot of that kind of visit in the remaining days
    booked_slots: int = 0  # confirmed appointments
    reserved_slots: int = 0  # held while someone confirms
    services: list[ServiceCapacityOut]
    schedulable_member_ids: list[str]
    unscheduled_member_ids: list[str]  # still need a visit but no slot fits them


class AddSlotsRequest(BaseModel):
    service: str  # the kind of visit to open slots for
    count: int = Field(ge=1, le=500)


class AddSlotsResult(BaseModel):
    added: int


class RunBatchResult(BaseModel):
    queued: int
    skipped: dict[str, int]
    processed: int


class SendBackRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ReopenRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class EligiblePatientOut(BaseModel):
    """A patient the New campaign form lists for the chosen care gap, before anything is saved."""

    patient_id: str  # the MRN
    full_name: str
    hospital: str
    eligible: bool
    exclusion_reason: str | None = None
    # May be ticked: eligible and not already enrolled in another active campaign for the
    # same care gap (`enrolled_in` names that campaign).
    selectable: bool = True
    enrolled_in: str | None = None
    is_member: bool = False  # already in this campaign (editing, or adding patients)


class CallPlanDayOut(BaseModel):
    """One day of the agent's calendar as one campaign sees it."""

    day: date
    slots: int  # the agent's 10-minute call slots in the Settings calling window
    first_slot: datetime | None  # start of the first slot; each next one is 10 minutes later
    # One per slot: made, callback, first, retry (this campaign), other, free, missed (no call)
    states: list[str]
    past: int  # slots already gone
    reserve: int  # kept free of first calls, for callbacks and retries
    made: int  # this campaign's calls made (or in progress)
    callbacks: int  # this campaign's callbacks booked
    first_calls: int  # this campaign's planned first calls
    retries: int  # this campaign's planned retries
    others: int  # every other campaign's calls (made, callbacks, planned)
    free: int
    missed: int  # slots that passed with no call
    in_campaign: bool
    is_past: bool  # a day before today


class CallPlanCallOut(BaseModel):
    starts_at: datetime
    kind: str  # first | retry
    patient_id: str | None  # the MRN; None in the campaign form's preview


class CallPlanSharingOut(BaseModel):
    campaign_id: str
    campaign_name: str
    planned: int


class CallPlanOut(BaseModel):
    """How the agent call planner shares the agent's slots with this campaign
    (docs/agent-call-planner.md). A campaign not running yet is planned as if approved now."""

    patients_to_call: int
    planned: int
    first_calls: int
    retries: int
    wont_fit: int  # no free slot before the end date
    later: int  # past the planning horizon (planned as the days come)
    first_call_day: date | None
    last_call_day: date | None
    calls_per_day: float
    share_of_agent: float  # 0..1 of the agent's slots in the days shown
    days: list[CallPlanDayOut]
    upcoming: list[CallPlanCallOut]
    sharing_with: list[CallPlanSharingOut]
