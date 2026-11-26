"""Who a worklist item goes to: decided by the system from the concern it is about.

When a call (or the nightly check, or a coordinator) creates a worklist item, the concern is read
from the item (its type and reason) and from the barriers the patient stated in that call. A
rule names the role that handles that concern, and the active person in that role with the
fewest open items gets it. Nobody claims items any more.

The app has four roles, so every concern maps to one of them (no other roles are added):

  Transportation or scheduling   -> Staff Coordinator
  Cost or financial concern      -> Staff Coordinator
  Clinical or medication question-> Staff Coordinator (reviews it with the clinical team)
  Emergency concern              -> Staff Coordinator (and it is listed for the Admin)
  General callback               -> Staff (an available staff member)
  Visit follow-up / other        -> Staff Coordinator

If nobody active holds that role, the Staff Coordinators are tried; if there is still nobody,
the item is left "unassigned" with assigned_role = staff_coordinator, never given to someone who
cannot work it, and the Admin sees an alert until it is assigned.
"""

from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.access.models import AppUser
from app.access.permissions import effective_permissions
from app.core.database import utc_now
from app.outreach.enums import AppRole, WorklistItemType, WorklistStatus
from app.outreach.models import CallOutcome, WorklistItem

AUTOMATIC = "automatic"
MANUAL = "manual"
FALLBACK_ROLE = AppRole.STAFF_COORDINATOR
UNASSIGNED_ALERT = (
    "{count} Worklist {items} could not be assigned because no active authorized user was "
    "available."
)
_COUNT_WORDS = {1: "One", 2: "Two", 3: "Three"}


class Concern(StrEnum):
    EMERGENCY = "emergency"
    CLINICAL = "clinical"
    COST = "cost"
    TRANSPORT_OR_SCHEDULING = "transport_or_scheduling"
    CALLBACK = "callback"
    FOLLOW_UP = "follow_up"
    GENERAL = "general"


@dataclass(frozen=True)
class Rule:
    label: str
    role: AppRole


RULES: dict[Concern, Rule] = {
    Concern.EMERGENCY: Rule("Emergency concern", AppRole.STAFF_COORDINATOR),
    Concern.CLINICAL: Rule("Clinical or medication question", AppRole.STAFF_COORDINATOR),
    Concern.COST: Rule("Cost or financial concern", AppRole.STAFF_COORDINATOR),
    Concern.TRANSPORT_OR_SCHEDULING: Rule(
        "Transportation or scheduling", AppRole.STAFF_COORDINATOR
    ),
    Concern.CALLBACK: Rule("General callback", AppRole.STAFF),
    Concern.FOLLOW_UP: Rule("Visit follow-up", AppRole.STAFF_COORDINATOR),
    Concern.GENERAL: Rule("General hand-off", AppRole.STAFF_COORDINATOR),
}

# Most serious first: an item about several things goes to whoever handles the worst one.
_WORDS: list[tuple[Concern, tuple[str, ...]]] = [
    (Concern.EMERGENCY, ("emergency", "crisis", "safety concern", "911", "988")),
    (Concern.CLINICAL, ("clinical", "nurse", "medication", "medicine", "insulin", "dose")),
    (Concern.COST, ("cost", "financ", "afford", "insurance", "pay")),
    (Concern.TRANSPORT_OR_SCHEDULING, ("transport", "ride", "schedul", "no slot")),
]
_BARRIER_CONCERN = {
    "BARRIER_COST": Concern.COST,
    "BARRIER_TRANSPORTATION": Concern.TRANSPORT_OR_SCHEDULING,
    "BARRIER_SCHEDULING": Concern.TRANSPORT_OR_SCHEDULING,
    "BARRIER_MEDICATION_ACCESS": Concern.CLINICAL,
}
_ORDER = list(Concern)


def concern_of(db: Session, item: WorklistItem) -> Concern:
    """What the item is about: its reason, and the barriers the patient named in its call."""
    found: list[Concern] = []
    text = (item.reason or "").lower()
    for concern, words in _WORDS:
        if any(word in text for word in words):
            found.append(concern)
    if item.source_conversation_id is not None:
        codes = db.scalars(
            select(CallOutcome.outcome_code).where(
                CallOutcome.conversation_id == item.source_conversation_id
            )
        )
        found += [_BARRIER_CONCERN[code] for code in codes if code in _BARRIER_CONCERN]
    if found:
        return min(found, key=_ORDER.index)
    if item.item_type is WorklistItemType.CALLBACK:
        return Concern.CALLBACK
    if item.item_type is WorklistItemType.FOLLOW_UP:
        return Concern.FOLLOW_UP
    return Concern.GENERAL


def _people_in(db: Session, role: AppRole) -> list[AppUser]:
    """Active people in the role who may be given worklist items."""
    users = db.scalars(
        select(AppUser).where(AppUser.is_active, AppUser.role == role).order_by(AppUser.full_name)
    ).all()
    return [
        user
        for user in users
        if "claim_worklist" in effective_permissions(user.role, user.permissions)
    ]


def _least_busy(db: Session, people: list[AppUser]) -> AppUser | None:
    if not people:
        return None
    load = dict(
        db.execute(
            select(WorklistItem.claimed_by, func.count())
            .where(
                WorklistItem.claimed_by.in_([person.user_id for person in people]),
                WorklistItem.status != WorklistStatus.RESOLVED,
            )
            .group_by(WorklistItem.claimed_by)
        ).all()
    )
    return min(people, key=lambda person: (load.get(person.user_id, 0), person.full_name))


def auto_assign(db: Session, actor_id: str | None, item: WorklistItem) -> WorklistItem:
    """Gives the item to the right person, or leaves it unassigned (for the Admin) when nobody
    active can take it. Saved on the item and in the audit log."""
    concern = concern_of(db, item)
    rule = RULES[concern]
    person = _least_busy(db, _people_in(db, rule.role))
    role = rule.role
    if person is None and rule.role is not FALLBACK_ROLE:
        person = _least_busy(db, _people_in(db, FALLBACK_ROLE))
        role = FALLBACK_ROLE
    item.assignment_source = AUTOMATIC
    item.assigned_at = utc_now()
    if person is None:
        item.claimed_by = None
        item.assigned_role = FALLBACK_ROLE.value
        item.status = WorklistStatus.UNASSIGNED
        detail = f"{rule.label}: no active {FALLBACK_ROLE.value} available, left unassigned"
    else:
        item.claimed_by = person.user_id
        item.assigned_role = role.value
        item.status = WorklistStatus.ASSIGNED
        detail = f"{rule.label}: assigned to {person.full_name} ({role.value})"
    db.flush()
    log_audit(db, actor_id, "worklist.auto_assign", "worklist_item", item.worklist_item_id, detail)
    return item


def unassigned_count(db: Session) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(WorklistItem)
            .where(WorklistItem.status == WorklistStatus.UNASSIGNED)
        )
        or 0
    )


def unassigned_alert(count: int) -> str | None:
    if count == 0:
        return None
    return UNASSIGNED_ALERT.format(
        count=_COUNT_WORDS.get(count, str(count)), items="item" if count == 1 else "items"
    )
