"""The Call Schedule: when the voice agent's outreach calls and callbacks happen.

Different from the appointment calendar: that one is when the patient attends the care-gap
visit; this one is when the agent talks to the patient. Read-only, and built from what is
already stored (no table of its own):

  Scheduled Callback   an open callback item with its time (the patient asked, or chose it in
                       the chat from the agent's free call times)
  Rescheduled Call     a callback whose time was moved by a coordinator
  Initial Outreach     a patient not yet called, in the slot the call planner gives them
  Follow-up Call       the planned retry for a patient to try again (attempts left, spacing
                       respected)
  ... and every call already placed, as Completed (or In progress while a chat is live).

Status: Scheduled (later), Ready (its hour has come), In progress (a live conversation),
Completed, Cancelled (a callback no longer needed), Missed (its hour passed, nobody called).
The agent makes one call at a time in 10-minute slots (09:00, 09:10, ...): every planned call takes
the next slot that is free in its calendar, after callbacks and calls already there, so two calls
never share a slot. Planned calls respect the campaign's dates and calling window, the patient's own
calling window, attempts left, retry spacing and the 24-hour lock after a failed identity check; a
daily limit can still push some of them later.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.core.database import as_utc
from app.outreach.agent_calendar import call_slots, slot_of
from app.outreach.call_planner import PlannedKind, agent_plan
from app.outreach.enums import WorklistItemType, WorklistStatus
from app.outreach.models import Conversation, OutreachAttempt, WorklistItem
from app.outreach.worklist import RESCHEDULE_ACTION
from app.reporting.context import member_context

AGENT_CALLED_BACK = "The voice agent called back"


class CallType(StrEnum):
    INITIAL_OUTREACH = "initial_outreach"
    SCHEDULED_CALLBACK = "scheduled_callback"
    RESCHEDULED_CALL = "rescheduled_call"
    FOLLOW_UP_CALL = "follow_up_call"


class CallStatus(StrEnum):
    SCHEDULED = "scheduled"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    MISSED = "missed"


@dataclass(frozen=True)
class ScheduledCall:
    campaign_member_id: str
    scheduled_at: datetime  # UTC
    call_type: CallType
    status: CallStatus
    worklist_item_id: str | None = None
    conversation_id: str | None = None
    reason: str | None = None


def _range(from_day: date, to_day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(from_day, time.min).astimezone().astimezone(UTC)
    end = datetime.combine(to_day + timedelta(days=1), time.min).astimezone().astimezone(UTC)
    return start, end


def _callback_status(item: WorklistItem, now: datetime, live_members: set[str]) -> CallStatus:
    if item.status is WorklistStatus.RESOLVED:
        notes = item.resolution_notes or ""
        return CallStatus.COMPLETED if notes.startswith(AGENT_CALLED_BACK) else CallStatus.CANCELLED
    if item.campaign_member_id in live_members:
        return CallStatus.IN_PROGRESS
    at = as_utc(item.callback_at)
    if now < at:
        return CallStatus.SCHEDULED
    if now < at + timedelta(hours=1):
        return CallStatus.READY
    return CallStatus.MISSED


def _callbacks(
    db: Session, start: datetime, end: datetime, now: datetime, live_members: set[str]
) -> list[ScheduledCall]:
    items = db.scalars(
        select(WorklistItem).where(
            WorklistItem.item_type == WorklistItemType.CALLBACK,
            WorklistItem.callback_at >= start,
            WorklistItem.callback_at < end,
        )
    ).all()
    moved = set(
        db.scalars(
            select(AuditEvent.resource_id).where(
                AuditEvent.action_type == RESCHEDULE_ACTION,
                AuditEvent.resource_id.in_([item.worklist_item_id for item in items]),
            )
        )
    )
    return [
        ScheduledCall(
            campaign_member_id=item.campaign_member_id,
            scheduled_at=as_utc(item.callback_at),
            call_type=(
                CallType.RESCHEDULED_CALL
                if item.worklist_item_id in moved
                else CallType.SCHEDULED_CALLBACK
            ),
            status=_callback_status(item, now, live_members),
            worklist_item_id=item.worklist_item_id,
            reason=item.reason,
        )
        for item in items
    ]


def _placed_calls(
    db: Session, start: datetime, end: datetime, live_members: set[str]
) -> list[ScheduledCall]:
    attempts = db.execute(
        select(OutreachAttempt, Conversation.conversation_id, Conversation.ended_at)
        .outerjoin(Conversation, Conversation.attempt_id == OutreachAttempt.attempt_id)
        .where(OutreachAttempt.dialed_at >= start, OutreachAttempt.dialed_at < end)
    ).all()
    member_ids = {attempt.campaign_member_id for attempt, _, _ in attempts}
    firsts = dict(
        db.execute(
            select(OutreachAttempt.campaign_member_id, func.min(OutreachAttempt.dialed_at))
            .where(OutreachAttempt.campaign_member_id.in_(member_ids))
            .group_by(OutreachAttempt.campaign_member_id)
        ).all()
    )
    calls = []
    for attempt, conversation_id, ended_at in attempts:
        first = firsts.get(attempt.campaign_member_id)
        is_first = first is not None and as_utc(first) == as_utc(attempt.dialed_at)
        live = conversation_id is not None and ended_at is None and (
            attempt.campaign_member_id in live_members
        )
        calls.append(
            ScheduledCall(
                campaign_member_id=attempt.campaign_member_id,
                scheduled_at=as_utc(attempt.dialed_at),
                call_type=CallType.INITIAL_OUTREACH if is_first else CallType.FOLLOW_UP_CALL,
                status=CallStatus.IN_PROGRESS if live else CallStatus.COMPLETED,
                conversation_id=conversation_id,
            )
        )
    return calls


def _planned_calls(
    db: Session, start: datetime, end: datetime, now: datetime
) -> list[ScheduledCall]:
    """The agent's planned calls (app.outreach.call_planner): each running campaign patient's
    next call, first call or retry, in the slot the planner shares out to their campaign."""
    if max(start, now) >= end:
        return []
    days = (end.astimezone().date() - now.astimezone().date()).days + 1
    plan = agent_plan(db, now, show_days=max(1, days))
    return [
        ScheduledCall(
            campaign_member_id=call.campaign_member_id,
            scheduled_at=call.slot,
            call_type=(
                CallType.FOLLOW_UP_CALL
                if call.kind is PlannedKind.RETRY
                else CallType.INITIAL_OUTREACH
            ),
            status=CallStatus.READY if call.slot <= now else CallStatus.SCHEDULED,
        )
        for call in plan.calls
        if call.campaign_member_id is not None and start <= call.slot < end
    ]


@dataclass(frozen=True)
class CallScheduleRow:
    call: ScheduledCall
    patient_id: str | None
    patient_name: str | None
    campaign_id: str | None
    campaign_name: str | None


def call_schedule(
    db: Session,
    from_day: date,
    to_day: date,
    now: datetime,
    live_members: set[str],
    campaign_id: str | None = None,
) -> list[CallScheduleRow]:
    """Every call in the days from `from_day` to `to_day` (inclusive, server local days), soonest
    first: callbacks, calls placed and the next planned runs."""
    start, end = _range(from_day, to_day)
    calls = [
        *_callbacks(db, start, end, now, live_members),
        *_placed_calls(db, start, end, live_members),
        *_planned_calls(db, start, end, now),
    ]
    context = member_context(db, (call.campaign_member_id for call in calls))
    rows = []
    for call in sorted(calls, key=lambda c: (c.scheduled_at, c.campaign_member_id)):
        member = context.get(call.campaign_member_id)
        if campaign_id is not None and (member is None or member.campaign_id != campaign_id):
            continue
        rows.append(
            CallScheduleRow(
                call=call,
                patient_id=member.patient_id if member else None,
                patient_name=member.patient_name if member else None,
                campaign_id=member.campaign_id if member else None,
                campaign_name=member.campaign_name if member else None,
            )
        )
    return rows


@dataclass(frozen=True)
class SlotRow:
    """One 10-minute slot of the agent's day: free, or the call(s) in it."""

    starts_at: datetime  # UTC
    calls: list[CallScheduleRow]


def agent_day(
    db: Session, day: date, now: datetime, live_members: set[str], campaign_id: str | None = None
) -> list[SlotRow]:
    """The agent's day slot by slot inside the calling window (09:00, 09:10, ...), each with the
    call it holds, so a person sees when the agent is busy and when it is free."""
    rows = call_schedule(db, day, day, now, live_members, campaign_id)
    by_slot: dict[datetime, list[CallScheduleRow]] = {}
    for row in rows:
        by_slot.setdefault(slot_of(row.call.scheduled_at), []).append(row)
    slots = call_slots(db, day)
    # A call outside the window (e.g. a patient's own time kept by a person) still shows.
    extra = sorted(set(by_slot) - set(slots))
    return [SlotRow(slot, by_slot.get(slot, [])) for slot in sorted([*slots, *extra])]