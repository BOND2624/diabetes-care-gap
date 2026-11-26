from datetime import datetime

from pydantic import BaseModel, Field

from app.api.schemas.common import OrmModel, UtcDateTime
from app.outreach.enums import WorklistItemType, WorklistStatus


class WorklistItemOut(OrmModel):
    worklist_item_id: str
    campaign_member_id: str
    item_type: WorklistItemType
    status: WorklistStatus
    reason: str
    callback_at: UtcDateTime | None
    # Who the item is assigned to (stored in worklist_items.claimed_by); None while unassigned.
    assigned_to: str | None = Field(default=None, validation_alias="claimed_by")
    resolved_by: str | None
    resolution_notes: str | None
    source_conversation_id: str | None
    updated_at: datetime
    patient_id: str | None = None  # the MRN
    patient_name: str | None = None
    hospital: str | None = None
    # The care gap to close and the free appointment slot suggested for it (open items only).
    care_gap_code: str | None = None
    suggested_slot_id: str | None = None
    suggested_slot_start: UtcDateTime | None = None
    campaign_id: str | None = None
    campaign_name: str | None = None
    assigned_to_name: str | None = None
    resolved_by_name: str | None = None
    # Automatic assignment: the role its concern needs, "automatic" or "manual", and when.
    assigned_role: str | None = None
    assignment_source: str | None = None
    assigned_at: UtcDateTime | None = None
    concern: str | None = None  # e.g. transport_or_scheduling, clinical, callback
    concern_label: str | None = None  # e.g. "Transportation or scheduling"
    reference: str | None = None  # short id shown to people, e.g. WL-3F2A9C10


class WorklistAlertsOut(BaseModel):
    """What the Admin (and coordinators) must act on: items nobody could be given."""

    unassigned: int
    message: str | None  # e.g. "One Worklist item could not be assigned because ..."


class WorklistItemCreate(BaseModel):
    campaign_member_id: str
    item_type: WorklistItemType
    reason: str
    callback_at: datetime | None = None


class WorklistItemUpdate(BaseModel):
    callback_at: datetime | None = None


class AssignRequest(BaseModel):
    user_id: str | None = None  # None: take the item off everyone (unassigned)


class AssigneeOut(BaseModel):
    """Someone an item can be assigned to: an active user who works the worklist."""

    user_id: str
    full_name: str
    role: str


class ResolveRequest(BaseModel):
    resolution_notes: str
    # Call this patient again: a paused patient goes back into the daily calls.
    resume_calls: bool = False
