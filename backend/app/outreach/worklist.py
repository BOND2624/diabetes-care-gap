"""Human follow-up items.

Items carry no priority: the agent records what happened, and the people working the list
decide what to do first. The list puts the least recently touched item first.

Every new item is assigned by the system (app/outreach/assignment.py); there is no claiming.
Its status follows the work: unassigned -> assigned -> in_progress -> resolved.
"""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.access.identity import Principal
from app.access.models import AppUser
from app.access.permissions import effective_permissions
from app.core.database import stamp, utc_now
from app.core.errors import ApiError, not_found
from app.outreach.assignment import MANUAL, auto_assign
from app.outreach.enums import (
    SafetyFlag,
    WorkflowStatus,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.models import CampaignMember, WorklistItem

SAFETY_REASON = {
    SafetyFlag.EMERGENCY: "Safety concern",
    SafetyFlag.CLINICAL: "Clinical question",
    SafetyFlag.MEDICATION_REQUEST: "Medication request",
}
REASON_SEPARATOR = "; "
REASON_MAX_LENGTH = 200  # worklist_items.reason is String(200)
RESCHEDULE_ACTION = "worklist.reschedule"


def get_item(db: Session, item_id: str) -> WorklistItem:
    item = db.get(WorklistItem, item_id)
    if item is None:
        raise not_found("Worklist item")
    return item


def create_item(
    db: Session,
    actor_id: str | None,
    campaign_member_id: str,
    item_type: WorklistItemType,
    reason: str,
    callback_at: datetime | None = None,
    source_conversation_id: str | None = None,
) -> WorklistItem:
    item = WorklistItem(
        campaign_member_id=campaign_member_id,
        item_type=item_type,
        reason=reason,
        callback_at=callback_at,
        source_conversation_id=source_conversation_id,
        status=WorklistStatus.UNASSIGNED,
    )
    stamp(item, actor_id)
    db.add(item)
    db.flush()
    log_audit(db, actor_id, "worklist.create", "worklist_item", item.worklist_item_id, reason)
    return auto_assign(db, actor_id, item)


VERIFY_SELF_REPORT_REASON = "Patient says the care is already done: get the records to confirm it"


def create_verification_once(
    db: Session, actor_id: str | None, campaign_member_id: str, conversation_id: str | None
) -> WorklistItem | None:
    """The patient said the care was already done elsewhere. The call closes their outreach, but
    the care gap stays open until someone sees the records; this item asks a person to do that.
    One open item per patient, however many calls repeat it. None when one is already open."""
    already_open = db.scalar(
        select(WorklistItem.worklist_item_id).where(
            WorklistItem.campaign_member_id == campaign_member_id,
            WorklistItem.item_type == WorklistItemType.FOLLOW_UP,
            WorklistItem.reason == VERIFY_SELF_REPORT_REASON,
            WorklistItem.status != WorklistStatus.RESOLVED,
        )
    )
    if already_open is not None:
        return None
    return create_item(
        db,
        actor_id,
        campaign_member_id,
        WorklistItemType.FOLLOW_UP,
        VERIFY_SELF_REPORT_REASON,
        source_conversation_id=conversation_id,
    )


def _with_reason(current: str, reason: str) -> str:
    """Adds a reason once, keeping the earlier ones, within the column's length."""
    if reason in current.split(REASON_SEPARATOR):
        return current
    combined = f"{current}{REASON_SEPARATOR}{reason}"
    if len(combined) <= REASON_MAX_LENGTH:
        return combined
    return combined[: REASON_MAX_LENGTH - 1] + "…"


def create_escalation_once(
    db: Session,
    actor_id: str | None,
    campaign_member_id: str,
    reason: str,
    conversation_id: str | None,
) -> WorklistItem | None:
    """One open escalation per call. A safety flag, its escalation outcome, or a second
    concern later in the same call add their reason to that item instead of a new one, so a
    person sees the whole event in one place. Returns the new item, or None when one existed.
    """
    if conversation_id is not None:
        already_open = db.scalar(
            select(WorklistItem).where(
                WorklistItem.source_conversation_id == conversation_id,
                WorklistItem.item_type == WorklistItemType.ESCALATION,
                WorklistItem.status != WorklistStatus.RESOLVED,
            )
        )
        if already_open is not None:
            updated = _with_reason(already_open.reason, reason)
            if updated != already_open.reason:
                already_open.reason = updated
                stamp(already_open, actor_id)
            return None
    item = create_item(
        db,
        actor_id,
        campaign_member_id,
        WorklistItemType.ESCALATION,
        reason,
        source_conversation_id=conversation_id,
    )
    from app.outreach.admin_email import email_admin, needs_admin_email

    if needs_admin_email(item):
        email_admin(db, item)  # the realtime agent's call ran out of time: a person calls back
    return item


def can_see_every_item(principal: Principal) -> bool:
    """Staff, who are given items to work, see only the items assigned to them. Coordinators
    who run the worklist (and the Admin) see every item, and so do people who only look on
    (the Campaign Coordinator, who follows what the calls produced but works no items)."""
    return principal.can("manage_worklist") or not principal.can("claim_worklist")


def check_can_open(principal: Principal, item: WorklistItem) -> None:
    """Staff cannot open an item assigned to someone else (or to nobody)."""
    if not can_see_every_item(principal) and item.claimed_by != principal.user_id:
        raise ApiError(403, "forbidden", "This worklist item is assigned to someone else")


def list_items(
    db: Session,
    status: WorklistStatus | None,
    item_type: WorklistItemType | None,
    page: int,
    page_size: int,
    assigned_to: str | None = None,
) -> tuple[Sequence[WorklistItem], int]:
    """`assigned_to` keeps one person's items (what a non-coordinator may see)."""
    query = select(WorklistItem)
    if status is not None:
        query = query.where(WorklistItem.status == status)
    if item_type is not None:
        query = query.where(WorklistItem.item_type == item_type)
    if assigned_to is not None:
        query = query.where(WorklistItem.claimed_by == assigned_to)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        # Least recently touched first (the table has no created_at), so waiting items rise.
        query.order_by(WorklistItem.updated_at, WorklistItem.worklist_item_id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return rows.all(), total


def assignable_users(db: Session) -> list[AppUser]:
    """Active users who work the worklist (may resolve items), by name."""
    users = db.scalars(select(AppUser).where(AppUser.is_active).order_by(AppUser.full_name)).all()
    return [
        user
        for user in users
        if "claim_worklist" in effective_permissions(user.role, user.permissions)
    ]


def assign_item(db: Session, actor_id: str, item_id: str, assignee_id: str | None) -> WorklistItem:
    """A coordinator or the Admin moves an item to another person (or to nobody), e.g. from the
    unassigned queue. The system assigned it first; this overrides it ("manual")."""
    item = get_item(db, item_id)
    if item.status is WorklistStatus.RESOLVED:
        raise ApiError(409, "already_resolved", "This item is already resolved")
    name = "nobody"
    if assignee_id is not None:
        assignee = next((u for u in assignable_users(db) if u.user_id == assignee_id), None)
        if assignee is None:
            raise ApiError(422, "not_assignable", "This person cannot be given worklist items")
        name = assignee.full_name
        item.assigned_role = assignee.role.value
        item.status = WorklistStatus.ASSIGNED
    else:
        item.status = WorklistStatus.UNASSIGNED
    item.claimed_by = assignee_id
    item.assignment_source = MANUAL
    item.assigned_at = utc_now()
    stamp(item, actor_id)
    log_audit(db, actor_id, "worklist.assign", "worklist_item", item_id, f"Assigned to {name}")
    return item


def start_item(db: Session, principal: Principal, item_id: str) -> WorklistItem:
    """The person it is assigned to (or a coordinator) starts working it: In progress."""
    item = get_item(db, item_id)
    if item.status is WorklistStatus.RESOLVED:
        raise ApiError(409, "already_resolved", "This item is already resolved")
    if item.claimed_by is None:
        raise ApiError(409, "not_assigned", "Assign this item to someone first")
    if item.claimed_by != principal.user_id and not principal.can("manage_worklist"):
        raise ApiError(403, "forbidden", "This worklist item is assigned to someone else")
    item.status = WorklistStatus.IN_PROGRESS
    stamp(item, principal.user_id)
    log_audit(
        db, principal.user_id, "worklist.start", "worklist_item", item_id, describe(db, item)
    )
    return item


def describe(db: Session, item: WorklistItem) -> str:
    """What an audit line says about an item, so it reads on its own: 'WL-3F2A9C10 · MRN-004 ·
    Clinical or medication question (Medication request) · assigned to Priya Raman'."""
    from app.outreach.assignment import RULES, concern_of

    member = db.get(CampaignMember, item.campaign_member_id)
    assignee = db.get(AppUser, item.claimed_by) if item.claimed_by else None
    parts = [
        f"WL-{item.worklist_item_id[:8].upper()}",
        member.patient_id if member else "unknown patient",
        f"{RULES[concern_of(db, item)].label} ({item.reason})",
        f"assigned to {assignee.full_name}" if assignee else "unassigned",
    ]
    return " · ".join(parts)[:500]


def _check_can_resume(db: Session, item: WorklistItem) -> CampaignMember:
    """Calls restart only for a paused patient, and only when nothing else is waiting on them
    (an emergency or a nurse question still open must not be called over)."""
    member = db.get(CampaignMember, item.campaign_member_id)
    if member is None:
        raise not_found("Campaign member")
    if member.workflow_status is WorkflowStatus.CLOSED:
        raise ApiError(
            409,
            "cannot_resume",
            "This patient said no or is finished, so they are not called again",
        )
    others_open = db.scalar(
        select(WorklistItem.worklist_item_id).where(
            WorklistItem.campaign_member_id == item.campaign_member_id,
            WorklistItem.worklist_item_id != item.worklist_item_id,
            WorklistItem.status != WorklistStatus.RESOLVED,
        )
    )
    if others_open is not None:
        raise ApiError(
            409,
            "other_items_open",
            "Another worklist item for this patient is still open; resolve it first",
        )
    return member


def resolve_item(
    db: Session,
    principal: Principal,
    item_id: str,
    resolution_notes: str,
    resume_calls: bool = False,
) -> WorklistItem:
    """`resume_calls`: the person handled it and the patient should be called again (e.g. a
    callback that did not reach them, or a corrected phone number). Paused becomes open."""
    item = get_item(db, item_id)
    if item.status is WorklistStatus.RESOLVED:
        raise ApiError(409, "already_resolved", "This item is already resolved")
    is_assignee = item.claimed_by == principal.user_id
    if not is_assignee and not principal.can("manage_worklist"):
        raise ApiError(
            403,
            "forbidden",
            "Only the person it is assigned to or a Staff Coordinator can resolve it",
        )
    member = _check_can_resume(db, item) if resume_calls else None
    if member is not None and member.workflow_status is WorkflowStatus.PAUSED:
        member.workflow_status = WorkflowStatus.OPEN
        stamp(member, principal.user_id)
        log_audit(
            db,
            principal.user_id,
            "campaign_member.resume",
            "campaign_member",
            member.campaign_member_id,
            "Calls resumed from the worklist",
        )
    item.status = WorklistStatus.RESOLVED
    item.resolved_by = principal.user_id
    item.resolution_notes = resolution_notes
    stamp(item, principal.user_id)
    log_audit(
        db, principal.user_id, "worklist.resolve", "worklist_item", item_id, describe(db, item)
    )
    return item


def update_item(
    db: Session,
    actor_id: str,
    item_id: str,
    callback_at: datetime | None,
) -> WorklistItem:
    item = get_item(db, item_id)
    if callback_at is not None:
        # The callback takes a 10-minute slot in the agent's calendar: one call per slot.
        from app.outreach.agent_calendar import hour_is_full

        if hour_is_full(db, callback_at, ignore_item_id=item_id):
            raise ApiError(
                409,
                "agent_busy",
                "The voice agent already has a call at that time (one call per 10 minutes); "
                "choose another time",
            )
        if item.callback_at is not None and item.callback_at != callback_at:
            # A booked call moved to another time: the Call Schedule shows it as rescheduled.
            log_audit(
                db, actor_id, RESCHEDULE_ACTION, "worklist_item", item_id,
                f"Moved to {callback_at.isoformat()}",
            )
        item.callback_at = callback_at
    stamp(item, actor_id)
    log_audit(db, actor_id, "worklist.update", "worklist_item", item_id)
    return item
