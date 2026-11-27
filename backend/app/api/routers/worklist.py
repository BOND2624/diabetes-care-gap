from collections.abc import Sequence
from datetime import datetime

from fastapi import APIRouter
from sqlalchemy.orm import Session

from app.api.dependencies import (
    CanClaimWorklist,
    CanManageWorklist,
    CanViewWorklist,
    DbSession,
    Paging,
)
from app.api.schemas.common import Page
from app.api.schemas.worklist import (
    AssigneeOut,
    AssignRequest,
    ResolveRequest,
    WorklistAlertsOut,
    WorklistItemCreate,
    WorklistItemOut,
    WorklistItemUpdate,
)
from app.outreach import worklist
from app.outreach.assignment import RULES, concern_of, unassigned_alert, unassigned_count
from app.outreach.enums import WorklistItemType, WorklistStatus
from app.outreach.models import WorklistItem
from app.reporting.context import member_context, user_names
from app.reporting.scheduling import worklist_suggestions

router = APIRouter(prefix="/worklist", tags=["worklist"])


def reference(item_id: str) -> str:
    """The short id people read and say: WL- and the first 8 characters of the id."""
    return f"WL-{item_id[:8].upper()}"


def _present(db: Session, items: Sequence[WorklistItem]) -> list[WorklistItemOut]:
    """Adds who the item is about, who holds it, why, and a free slot for the care gap."""
    context = member_context(db, (item.campaign_member_id for item in items))
    names = user_names(db, [u for item in items for u in (item.claimed_by, item.resolved_by)])
    # item.claimed_by holds who the item is assigned to.
    suggestions = worklist_suggestions(db, items)
    presented = []
    for item in items:
        member = context.get(item.campaign_member_id)
        suggestion = suggestions.get(item.worklist_item_id)
        slot = suggestion.slot if suggestion else None
        concern = concern_of(db, item)
        presented.append(
            WorklistItemOut.model_validate(item).model_copy(
                update={
                    "patient_id": member.patient_id if member else None,
                    "patient_name": member.patient_name if member else None,
                    "hospital": member.hospital if member else None,
                    "campaign_id": member.campaign_id if member else None,
                    "campaign_name": member.campaign_name if member else None,
                    "assigned_to_name": names.get(item.claimed_by or ""),
                    "resolved_by_name": names.get(item.resolved_by or ""),
                    "care_gap_code": suggestion.care_gap_code if suggestion else None,
                    "suggested_slot_id": slot.slot_id if slot else None,
                    "suggested_slot_start": (
                        datetime.combine(slot.appointment_date, slot.start_time) if slot else None
                    ),
                    "assigned_role": item.assigned_role,
                    "assignment_source": item.assignment_source,
                    "assigned_at": item.assigned_at,
                    "concern": concern.value,
                    "concern_label": RULES[concern].label,
                    "reference": reference(item.worklist_item_id),
                }
            )
        )
    return presented


def _one(db: Session, item: WorklistItem) -> WorklistItemOut:
    return _present(db, [item])[0]


@router.get("")
def list_items(
    db: DbSession,
    principal: CanViewWorklist,
    paging: Paging,
    status: WorklistStatus | None = None,
    type: WorklistItemType | None = None,
) -> Page[WorklistItemOut]:
    """Coordinators who run the worklist (and the Admin) see every item, including the
    unassigned queue; anyone else sees only the items assigned to them."""
    mine = None if worklist.can_see_every_item(principal) else principal.user_id
    rows, total = worklist.list_items(db, status, type, paging.page, paging.page_size, mine)
    items = _present(db, rows)
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("", status_code=201)
def create_item(
    body: WorklistItemCreate, db: DbSession, principal: CanManageWorklist
) -> WorklistItemOut:
    item = worklist.create_item(
        db,
        principal.user_id,
        body.campaign_member_id,
        body.item_type,
        body.reason,
        body.callback_at,
    )
    return _one(db, item)


@router.get("/assignees")
def list_assignees(db: DbSession, _: CanManageWorklist) -> list[AssigneeOut]:
    """Who an item can be assigned to: active users who work the worklist."""
    return [
        AssigneeOut(user_id=user.user_id, full_name=user.full_name, role=user.role.value)
        for user in worklist.assignable_users(db)
    ]


@router.get("/alerts")
def worklist_alerts(db: DbSession, _: CanManageWorklist) -> WorklistAlertsOut:
    """Items the system could not give to anyone (no active person in the role)."""
    count = unassigned_count(db)
    return WorklistAlertsOut(unassigned=count, message=unassigned_alert(count))


@router.get("/{item_id}")
def get_item(item_id: str, db: DbSession, principal: CanViewWorklist) -> WorklistItemOut:
    """One item (the Chat's "Chat on behalf of Worklist item" line): only for the person it is
    assigned to, or a coordinator who runs the list."""
    item = worklist.get_item(db, item_id)
    worklist.check_can_open(principal, item)
    return _one(db, item)


@router.post("/{item_id}/assign")
def assign_item(
    item_id: str, body: AssignRequest, db: DbSession, principal: CanManageWorklist
) -> WorklistItemOut:
    """A coordinator or the Admin reassigns an item (or assigns one nobody could be given).
    There is no claiming: every new item is assigned by the system."""
    return _one(db, worklist.assign_item(db, principal.user_id, item_id, body.user_id))


@router.post("/{item_id}/start")
def start_item(item_id: str, db: DbSession, principal: CanClaimWorklist) -> WorklistItemOut:
    """The assigned person starts working the item: Assigned -> In progress."""
    return _one(db, worklist.start_item(db, principal, item_id))


@router.post("/{item_id}/resolve")
def resolve_item(
    item_id: str, body: ResolveRequest, db: DbSession, principal: CanClaimWorklist
) -> WorklistItemOut:
    item = worklist.resolve_item(db, principal, item_id, body.resolution_notes, body.resume_calls)
    return _one(db, item)


@router.patch("/{item_id}")
def update_item(
    item_id: str, body: WorklistItemUpdate, db: DbSession, principal: CanManageWorklist
) -> WorklistItemOut:
    item = worklist.update_item(db, principal.user_id, item_id, body.callback_at)
    return _one(db, item)
