"""The voice agent's calling calendar.

The agent calls in 10-minute call slots, Monday to Friday, inside the calling window from
Settings: one call per slot (09:00, 09:10, ...), and at most `agent_calls_per_hour` calls in any
hour (Settings). A slot is used by a call already placed in it or by a callback booked into it,
so a patient who asked "call me back on Thursday" keeps their place, and every new call (a
callback, a moved callback, the next outreach call) goes into the first free slot. Everything
is read from the database: calls are outreach attempts (dialed_at), callbacks are open callback
worklist items (callback_at).
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.system_settings import agent_calls_per_hour, list_settings
from app.core.database import as_utc
from app.outreach.enums import WorklistItemType, WorklistStatus
from app.outreach.models import CampaignMember, OutreachAttempt, Patient, WorklistItem

WORKDAYS = range(5)  # Monday to Friday
LOOK_AHEAD_DAYS = 21  # how far the agent looks for a free slot for a callback
# The agent makes one call at a time. A call lasts at most 10 minutes (MAX_CALL_SECONDS), so each
# call takes a 10-minute slot: 09:00, 09:10, 09:20... Before any call is booked, the agent checks
# its schedule and takes the first free slot, so two calls never land at the same time.
CALL_SLOT_MINUTES = 10
TIMES_OFFERED = 8  # free call times the chat shows for one day


def calling_hours(db: Session) -> list[int]:
    """The hours the agent calls in: each hour that starts inside the Settings calling window."""
    settings = list_settings(db)
    start = time.fromisoformat(settings["calling_window_start"])
    end = time.fromisoformat(settings["calling_window_end"])
    first = start.hour + (1 if start.minute else 0)
    return [hour for hour in range(first, 24) if time(hour) < end]


def hour_start(day: date, hour: int) -> datetime:
    """The start of a calling hour on the server's (clinic's) clock, as UTC."""
    return datetime.combine(day, time(hour)).astimezone().astimezone(UTC)


def _range(start: datetime) -> tuple[datetime, datetime]:
    return start, start + timedelta(hours=1)


def calls_in(db: Session, start: datetime, end: datetime) -> int:
    query = select(func.count()).select_from(OutreachAttempt)
    query = query.where(OutreachAttempt.dialed_at >= start, OutreachAttempt.dialed_at < end)
    return db.scalar(query) or 0


def callbacks_in(
    db: Session, start: datetime, end: datetime, ignore_item_id: str | None = None
) -> list[WorklistItem]:
    query = select(WorklistItem).where(
        WorklistItem.item_type == WorklistItemType.CALLBACK,
        WorklistItem.status != WorklistStatus.RESOLVED,
        WorklistItem.callback_at >= start,
        WorklistItem.callback_at < end,
    )
    if ignore_item_id is not None:
        query = query.where(WorklistItem.worklist_item_id != ignore_item_id)
    return list(db.scalars(query.order_by(WorklistItem.callback_at)))


def used_in_hour(db: Session, start: datetime, ignore_item_id: str | None = None) -> int:
    """Calls already placed in the hour plus the callbacks booked into it."""
    begin, end = _range(start)
    return calls_in(db, begin, end) + len(callbacks_in(db, begin, end, ignore_item_id))


def slot_of(moment: datetime) -> datetime:
    """The start of the 10-minute call slot `moment` falls in (on the clinic's clock), as UTC."""
    local = as_utc(moment).astimezone()
    start = local.replace(minute=local.minute - local.minute % CALL_SLOT_MINUTES, second=0,
                          microsecond=0)
    return start.astimezone(UTC)


def call_slots(db: Session, day: date) -> list[datetime]:
    """Every 10-minute call slot of a working day inside the Settings calling window, as UTC."""
    if day.weekday() not in WORKDAYS:
        return []
    settings = list_settings(db)
    start = time.fromisoformat(settings["calling_window_start"])
    end = time.fromisoformat(settings["calling_window_end"])
    moment = datetime.combine(day, start)
    moment = moment.replace(minute=moment.minute - moment.minute % CALL_SLOT_MINUTES)
    slots = []
    while moment.time() < end and moment.date() == day:
        if moment.time() >= start:
            slots.append(moment.astimezone().astimezone(UTC))
        moment += timedelta(minutes=CALL_SLOT_MINUTES)
    return slots


def slots_taken(
    db: Session, start: datetime, end: datetime, ignore_item_id: str | None = None
) -> dict[datetime, int]:
    """How many calls each 10-minute slot already holds between `start` and `end`: calls placed
    and callbacks booked. The agent makes one call at a time, so a slot with one is taken."""
    moments = list(
        db.scalars(
            select(OutreachAttempt.dialed_at).where(
                OutreachAttempt.dialed_at >= start, OutreachAttempt.dialed_at < end
            )
        )
    )
    moments += [item.callback_at for item in callbacks_in(db, start, end, ignore_item_id)]
    taken: dict[datetime, int] = {}
    for moment in moments:
        slot = slot_of(moment)
        taken[slot] = taken.get(slot, 0) + 1
    return taken


def room_this_hour(db: Session, moment: datetime) -> int:
    """How many more calls the agent may place in the hour `moment` falls in: one per 10-minute
    slot of the hour not yet holding a call, and never more than the hourly limit allows. (The
    calling windows are separate gates with their own skip reasons.)"""
    local = moment.astimezone()
    start = hour_start(local.date(), local.hour)
    by_limit = max(0, agent_calls_per_hour(db) - used_in_hour(db, start))
    taken = slots_taken(db, start, start + timedelta(hours=1))
    free_slots = 60 // CALL_SLOT_MINUTES - len(taken)
    return max(0, min(by_limit, free_slots))


def _fits_patient(patient: Patient | None, moment: time) -> bool:
    if patient is None or patient.calling_window_start is None:
        return True
    end = patient.calling_window_end or time.max
    return patient.calling_window_start <= moment < end


class Calendar:
    """The agent's schedule over a stretch of days, read once: which 10-minute slots are taken
    (one call each) and how many calls each hour already holds (the hourly limit)."""

    def __init__(self, db: Session, first_day: date, ignore_item_id: str | None = None) -> None:
        self._db = db
        self.cap = agent_calls_per_hour(db)
        begin = hour_start(first_day, 0)
        self.taken = slots_taken(db, begin, begin + timedelta(days=LOOK_AHEAD_DAYS),
                                 ignore_item_id)
        self.per_hour: dict[datetime, int] = {}
        for slot, count in self.taken.items():
            hour = slot_of(slot).astimezone().replace(minute=0).astimezone(UTC)
            self.per_hour[hour] = self.per_hour.get(hour, 0) + count

    def is_free(self, slot: datetime) -> bool:
        hour = slot.astimezone().replace(minute=0).astimezone(UTC)
        return slot not in self.taken and self.per_hour.get(hour, 0) < self.cap

    def take(self, slot: datetime) -> None:
        """Marks a slot as used (for planning several calls in a row)."""
        self.taken[slot] = self.taken.get(slot, 0) + 1
        hour = slot.astimezone().replace(minute=0).astimezone(UTC)
        self.per_hour[hour] = self.per_hour.get(hour, 0) + 1

    def free_slots(
        self, day: date, after: datetime, patient: Patient | None = None
    ) -> list[datetime]:
        return [
            slot
            for slot in call_slots(self._db, day)
            if slot >= as_utc(after)
            and _fits_patient(patient, slot.astimezone().time())
            and self.is_free(slot)
        ]


def first_free_hour(
    db: Session, after: datetime, patient: Patient | None = None, ignore_item_id: str | None = None
) -> datetime | None:
    """The agent's first free 10-minute call slot starting at or after `after`: a weekday,
    inside the calling window and the patient's own calling hours, with no call in it yet and
    room left in its hour. None if there is none in 3 weeks. (The name stays from when the
    calendar counted whole hours.)"""
    first_day = after.astimezone().date()
    calendar = Calendar(db, first_day, ignore_item_id)
    for offset in range(LOOK_AHEAD_DAYS):
        free = calendar.free_slots(first_day + timedelta(days=offset), after, patient)
        if free:
            return free[0]
    return None


def free_call_days(
    db: Session, after: datetime, patient: Patient | None = None, limit: int = 2
) -> list[tuple[date, list[datetime]]]:
    """The next `limit` working days from `after` that still have free call slots (inside the
    calling window and the patient's own calling hours), each with ALL its free 10-minute slots,
    as UTC. The chat says how many are free and offers the first TIMES_OFFERED as buttons."""
    first_day = after.astimezone().date()
    calendar = Calendar(db, first_day)
    found: list[tuple[date, list[datetime]]] = []
    for offset in range(LOOK_AHEAD_DAYS):
        day = first_day + timedelta(days=offset)
        free = calendar.free_slots(day, after, patient)
        if free:
            found.append((day, free))
        if len(found) >= limit:
            break
    return found


def hour_is_full(db: Session, moment: datetime, ignore_item_id: str | None = None) -> bool:
    """The agent cannot take a call at `moment`: its 10-minute slot already holds a call, or the
    hour has reached the hourly limit."""
    local = moment.astimezone()
    start = hour_start(local.date(), local.hour)
    if used_in_hour(db, start, ignore_item_id) >= agent_calls_per_hour(db):
        return True
    slot = slot_of(moment)
    return bool(slots_taken(db, slot, slot + timedelta(minutes=CALL_SLOT_MINUTES), ignore_item_id))

def book_callback(db: Session, item: WorklistItem, after: datetime) -> datetime | None:
    """The agent books a callback the patient asked for into its first free hour from `after`
    (the next working day). Sets the item's callback time; returns it (None if all full)."""
    member = db.get(CampaignMember, item.campaign_member_id)
    patient = db.get(Patient, member.patient_id) if member else None
    when = first_free_hour(db, after, patient, item.worklist_item_id)
    if when is not None:
        item.callback_at = when
    return when


def next_working_morning(moment: datetime) -> datetime:
    """Callbacks are booked from the next working day on, never later the same day."""
    day = moment.astimezone().date() + timedelta(days=1)
    while day.weekday() not in WORKDAYS:
        day += timedelta(days=1)
    return datetime.combine(day, time.min).astimezone()


@dataclass
class CalendarHour:
    hour: int
    calls: int
    callbacks: list[WorklistItem] = field(default_factory=list)

    @property
    def used(self) -> int:
        return self.calls + len(self.callbacks)


@dataclass
class CalendarDay:
    day: date
    hours: list[CalendarHour]


def week(db: Session, monday: date) -> tuple[int, list[int], list[CalendarDay]]:
    """Monday to Friday of the week starting `monday`: per calling hour, the calls placed and
    the callbacks booked. Returns (calls per hour, the hours, the days)."""
    hours = calling_hours(db)
    days = []
    for offset in WORKDAYS:
        day = monday + timedelta(days=offset)
        rows = []
        for hour in hours:
            begin, end = _range(hour_start(day, hour))
            rows.append(CalendarHour(hour, calls_in(db, begin, end), callbacks_in(db, begin, end)))
        days.append(CalendarDay(day, rows))
    return agent_calls_per_hour(db), hours, days
