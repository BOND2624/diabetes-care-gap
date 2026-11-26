"""Demo history: users, one campaign per status (completed, running, draft), and calls run
through the real pipeline.

`python -m app.outreach.seed --demo` runs this once after the base seed. Nothing is written
directly except timestamps: every campaign, member, call, conversation, outcome, worklist item
and appointment is created by the same services the API and the call worker use, so the data
obeys every rule (gates, verification, safety, one headline per call, audit).

Calls are placed "today" and then moved back to the day they are meant to have happened, so
the dashboard shows a few weeks of activity. Audit events are append-only and are never moved:
they show when the seed actually ran.
"""

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.access.identity import Principal
from app.access.models import AppUser
from app.access.users import create_user
from app.conversation.worker import drain_queue
from app.outreach import appointments, campaigns, worklist
from app.outreach.batches import queue_batch
from app.outreach.eligibility import build_members
from app.outreach.enums import (
    AppointmentStatus,
    AppRole,
    CampaignStatus,
    EligibilityStatus,
    OutcomeStatus,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.job_queue import InMemoryJobQueue
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CallOutcome,
    Campaign,
    CampaignMember,
    Conversation,
    ConversationTurn,
    OutreachAttempt,
    WorklistItem,
)
from app.outreach.outcomes import NewOutcome, record_outcomes
from app.outreach.pack import DomainPack

DEMO_USERS = (
    ("coordinator@example.com", "Priya Raman", AppRole.STAFF_COORDINATOR),
    ("campaigns@example.com", "Marcus Bell", AppRole.CAMPAIGN_COORDINATOR),
    ("outreach@example.com", "Sam Ortiz", AppRole.STAFF),  # one Staff user works the worklist
)
ALWAYS_OPEN = (time(0, 0), time(23, 59, 59))  # while seeding, so calls run at any hour
# Each seeded calling day runs at these times, one inside each synthetic patient's preferred
# window (morning, afternoon, evening), as the daily scheduler does. The calls are then dated
# within two hours of the run, which stays inside both the patient's and the campaign's window.
CALLING_RUNS = (time(10, 0), time(14, 0), time(17, 0))
RESOLUTION_NOTES = {
    "Emergency": "Live nurse joined; patient connected to 911. Follow-up call confirmed safe.",
    "Mental health crisis": "Warm transfer to 988 completed. Behavioral health team notified.",
    "Clinical question for a nurse": "Nurse called back and answered the question same day.",
    "Care coordinator hand-off": "Coordinator arranged help with the stated barrier.",
    "Patient asked for a person": "Staff member called back and completed the outreach.",
    "Scheduler callback": "Scheduler found an opening and booked the visit.",
    "Data correction": "Phone number confirmed with the clinic and corrected.",
    "Clinical question": "Nurse called back and answered the question same day.",
    "Medication request": "Request passed to the prescribing provider; patient informed.",
    "Safety concern": "Clinical team confirmed the patient is safe.",
}


class SeededDialer:
    """Reproducible answer rates: about 7 in 10 calls connect."""

    RESULTS = ("connected",) * 7 + ("no_answer", "no_answer", "busy")

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng

    def start_call(self, outreach_job_id: str) -> str:
        return self._rng.choice(self.RESULTS)


class RoundRobinScripts:
    """Plays every scenario in turn, so each of them appears in the demo data."""

    def __init__(self) -> None:
        self._next = 0

    def __call__(self, attempt_id: str, script_count: int) -> int:
        index = self._next % script_count
        self._next += 1
        return index


@dataclass
class DemoSummary:
    passwords: dict[str, str] = field(default_factory=dict)
    campaigns: dict[str, str] = field(default_factory=dict)
    calls: int = 0


def _ensure_users(db: Session, admin_id: str, summary: DemoSummary) -> dict[AppRole, str]:
    ids: dict[AppRole, str] = {}
    for email, name, role in DEMO_USERS:
        user = db.scalar(select(AppUser).where(AppUser.email == email))
        if user is None:
            user, password = create_user(db, admin_id, email, name, role)
            summary.passwords[email] = password
        ids.setdefault(role, user.user_id)
    return ids


def _new_campaign(
    db: Session,
    actor_id: str,
    name: str,
    gap_codes: list[str],
    start: date,
    end: date,
    daily_limit: int,
) -> Campaign:
    return campaigns.create_campaign(
        db,
        actor_id,
        campaign_name=name,
        start_date=start,
        end_date=end,
        gap_codes=gap_codes,
        calling_window_start=ALWAYS_OPEN[0],
        calling_window_end=ALWAYS_OPEN[1],
        max_attempts=3,
        daily_call_limit=daily_limit,
    )


def _move_to(db: Session, campaign_id: str, target: CampaignStatus, actor_id: str) -> None:
    campaigns.change_status(db, actor_id, campaign_id, target)


def _local_moment(day: date, run_at: time, rng: random.Random) -> datetime:
    """A time within two hours after the calling run on that day, stored as UTC."""
    local = datetime.combine(day, time(run_at.hour + rng.randint(0, 1), rng.randint(0, 59)))
    return local.astimezone().astimezone(UTC)


def _backdate_round(
    db: Session, attempt_ids: list[str], day: date, run_at: time, rng: random.Random
) -> None:
    """Moves one run of calls, and every row they produced, to the day they belong to."""
    for attempt_id in attempt_ids:
        dialed = _local_moment(day, run_at, rng)
        db.execute(
            update(OutreachAttempt)
            .where(OutreachAttempt.attempt_id == attempt_id)
            .values(dialed_at=dialed, updated_at=dialed)
        )
        conversation = db.scalar(select(Conversation).where(Conversation.attempt_id == attempt_id))
        ended = dialed
        if conversation is not None:
            turns = db.scalars(
                select(ConversationTurn).where(
                    ConversationTurn.conversation_id == conversation.conversation_id
                )
            ).all()
            started = dialed + timedelta(seconds=8)
            ended = started + timedelta(seconds=25 * max(len(turns), 1))
            conversation.started_at = started
            conversation.ended_at = ended
            conversation.updated_at = ended
            if conversation.verification_passed_at is not None:
                conversation.verification_passed_at = started + timedelta(seconds=50)
            for turn in turns:
                turn.updated_at = started + timedelta(seconds=25 * turn.sequence_number)
            db.execute(
                update(WorklistItem)
                .where(WorklistItem.source_conversation_id == conversation.conversation_id)
                .values(updated_at=ended)
            )
        db.execute(
            update(CallOutcome).where(CallOutcome.attempt_id == attempt_id).values(updated_at=ended)
        )
    db.flush()


def _run_rounds(
    db: Session,
    pack: DomainPack,
    campaign_id: str,
    days_ago: list[int],
    rng: random.Random,
    summary: DemoSummary,
    scripts: RoundRobinScripts,
) -> None:
    """Each round is one calling day of several runs: at each run, queue what the gates allow
    (patients' calling windows included), place the calls, backdate them to that day.

    The gates are judged at the run's time today, so the result does not depend on the hour the
    seed is run. Retry spacing keeps a patient to one call per day across the runs.
    """
    today = date.today()
    for offset in days_ago:
        placed: list[tuple[time, list[str]]] = []
        for run_at in CALLING_RUNS:
            moment = datetime.combine(today, run_at).astimezone()
            before = set(db.scalars(select(OutreachAttempt.attempt_id)))
            queue = InMemoryJobQueue()
            # The seed backdates its calls, so the agent's hourly cap is not applied here.
            queue_batch(db, queue, campaign_id, moment, hourly_cap=False)
            summary.calls += drain_queue(db, queue, pack, SeededDialer(rng), scripts, moment=moment)
            db.flush()
            new = [a for a in db.scalars(select(OutreachAttempt.attempt_id)) if a not in before]
            placed.append((run_at, new))
        # Only after the day's last run: until then the calls must still count as today's, for
        # the daily limit and retry spacing.
        if offset > 0:
            for run_at, attempt_ids in placed:
                _backdate_round(db, attempt_ids, today - timedelta(days=offset), run_at, rng)


def _campaign_items(db: Session, campaign_id: str) -> list[WorklistItem]:
    return list(
        db.scalars(
            select(WorklistItem)
            .join(
                CampaignMember,
                CampaignMember.campaign_member_id == WorklistItem.campaign_member_id,
            )
            .where(CampaignMember.campaign_id == campaign_id)
            .order_by(WorklistItem.updated_at)
        )
    )


def _work_the_worklist(
    db: Session,
    campaign_id: str,
    users: dict[AppRole, str],
    rng: random.Random,
    resolve_share: float,
) -> None:
    """The coordinator assigns items to staff and resolves the older ones, as a real team would;
    some stay unassigned, waiting for the coordinator."""
    coordinator = users[AppRole.STAFF_COORDINATOR]
    staff = [users[AppRole.STAFF], users[AppRole.STAFF_COORDINATOR]]
    for item in _campaign_items(db, campaign_id):
        if item.item_type is WorklistItemType.CALLBACK and item.callback_at is None:
            when = datetime.combine(date.today() + timedelta(days=rng.randint(1, 5)), time(10))
            worklist.update_item(db, coordinator, item.worklist_item_id, when.astimezone())
        roll = rng.random()
        if roll < resolve_share:
            worklist.assign_item(db, coordinator, item.worklist_item_id, rng.choice(staff))
            note = RESOLUTION_NOTES.get(item.reason, "Followed up with the patient by phone.")
            principal = _principal(db, coordinator)
            worklist.resolve_item(db, principal, item.worklist_item_id, note)
        elif roll < resolve_share + 0.25:
            worklist.assign_item(db, coordinator, item.worklist_item_id, rng.choice(staff))


SAMPLE_CALLBACKS = (
    ("Asked for a call after 5 pm", 1, 17),
    ("Wants to talk to family before booking", 1, 11),
    ("Prefers a call after lunch", 2, 14),
    ("Busy at work, call back tomorrow morning", 1, 9),
    ("Asked to call back next week", 6, 14),
    ("Driving, asked for a call later today", 0, 18),
)
SAMPLE_FOLLOW_UPS = (
    "Attendance not confirmed",
    "Lab result not received after visit",
    "Eye exam report not received from the clinic",
    "Patient said they went; no record from the provider yet",
    "Appointment missed; needs a new date",
)


def add_sample_worklist(db: Session) -> dict[str, int]:
    """Open callbacks and follow-ups for patients in running campaigns, so those tabs show work.

    A patient gets at most one open item of each type: patients who already have one are
    skipped, so running it again adds only what is still missing.
    """
    members = db.scalars(
        select(CampaignMember)
        .join(Campaign, Campaign.campaign_id == CampaignMember.campaign_id)
        .where(
            Campaign.status == CampaignStatus.RUNNING,
            CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
        )
        .order_by(CampaignMember.patient_id)
    ).all()
    busy = {
        (row.campaign_member_id, row.item_type)
        for row in db.scalars(
            select(WorklistItem).where(WorklistItem.status != WorklistStatus.RESOLVED)
        )
    }
    today = date.today()
    added = {"callbacks": 0, "follow_ups": 0}
    wanted: list[tuple[WorklistItemType, str, datetime | None]] = [
        (
            WorklistItemType.CALLBACK,
            reason,
            datetime.combine(today + timedelta(days=days), time(hour)).astimezone(),
        )
        for reason, days, hour in SAMPLE_CALLBACKS
    ] + [(WorklistItemType.FOLLOW_UP, reason, None) for reason in SAMPLE_FOLLOW_UPS]
    for item_type, reason, callback_at in wanted:
        member = next((m for m in members if (m.campaign_member_id, item_type) not in busy), None)
        if member is None:
            continue
        worklist.create_item(
            db, None, member.campaign_member_id, item_type, reason, callback_at=callback_at
        )
        busy.add((member.campaign_member_id, item_type))
        added["callbacks" if item_type is WorklistItemType.CALLBACK else "follow_ups"] += 1
    return added


def _principal(db: Session, user_id: str) -> Principal:
    user = db.get(AppUser, user_id)
    return Principal(user_id=user.user_id, role=user.role)


def _close_out_appointments(
    db: Session, campaign_id: str, coordinator: str, rng: random.Random
) -> None:
    """The finished campaign's visits happened: most attended, some missed."""
    rows = db.scalars(
        select(Appointment)
        .join(CampaignMember, CampaignMember.campaign_member_id == Appointment.campaign_member_id)
        .where(CampaignMember.campaign_id == campaign_id)
    ).all()
    for index, appointment in enumerate(rows):
        slot = db.get(AppointmentSlot, appointment.slot_id)
        visit_day = date.today() - timedelta(days=rng.randint(3, 18))
        while visit_day.weekday() >= 5:
            visit_day -= timedelta(days=1)
        slot.appointment_date = visit_day
        appointment.appointment_start = appointments.slot_start(slot)
        db.flush()
        if index % 5 == 4:
            status = AppointmentStatus.NO_SHOW
        else:
            status = AppointmentStatus.COMPLETED
        appointments.change_status(db, coordinator, appointment.appointment_id, status)


def _cancel_one(db: Session, campaign_id: str, coordinator: str) -> None:
    appointment = db.scalar(
        select(Appointment)
        .join(CampaignMember, CampaignMember.campaign_member_id == Appointment.campaign_member_id)
        .where(
            CampaignMember.campaign_id == campaign_id,
            Appointment.status == AppointmentStatus.BOOKED,
        )
        .limit(1)
    )
    if appointment is not None:
        appointments.change_status(
            db, coordinator, appointment.appointment_id, AppointmentStatus.CANCELLED
        )


def _flag_wrong_numbers(db: Session, campaign_id: str, coordinator: str) -> None:
    """A coordinator reviews wrong numbers and asks for the contact details to be corrected."""
    attempts = db.scalars(
        select(OutreachAttempt)
        .join(
            CampaignMember, CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id
        )
        .join(CallOutcome, CallOutcome.attempt_id == OutreachAttempt.attempt_id)
        .where(
            CampaignMember.campaign_id == campaign_id,
            CallOutcome.outcome_code == "WRONG_NUMBER",
        )
        .limit(3)
    ).all()
    for attempt in attempts:
        conversation = db.scalar(
            select(Conversation).where(Conversation.attempt_id == attempt.attempt_id)
        )
        record_outcomes(
            db,
            coordinator,
            attempt.attempt_id,
            [NewOutcome("ESCALATE_DATA_CORRECTION", next_action="Confirm phone number")],
            conversation.conversation_id if conversation else None,
        )


def _settle_windows(db: Session, campaign_ids: list[str]) -> None:
    """After seeding, campaigns get ordinary daytime calling windows."""
    db.execute(
        update(Campaign)
        .where(Campaign.campaign_id.in_(campaign_ids))
        .values(calling_window_start=time(9, 0), calling_window_end=time(19, 0))
    )


def seed_demo(db: Session, pack: DomainPack, admin_id: str) -> DemoSummary | None:
    """Returns None when campaigns already exist, so it is safe to run twice."""
    if db.scalar(select(Campaign.campaign_id).limit(1)) is not None:
        return None
    rng = random.Random(2026)
    scripts = RoundRobinScripts()
    summary = DemoSummary()
    users = _ensure_users(db, admin_id, summary)
    coordinator = users[AppRole.STAFF_COORDINATOR]
    planner = users[AppRole.CAMPAIGN_COORDINATOR]
    today = date.today()

    # 1. Completed: ran three weeks ago, visits have happened. While its calls are placed it
    # still has bookable days ahead (visits are offered only inside a campaign's dates); its
    # visits are then moved into the past and its end date set back.
    done = _new_campaign(
        db,
        planner,
        "HbA1c Test Outreach",
        ["A1c"],
        today - timedelta(days=35),
        today + timedelta(days=21),
        daily_limit=30,
    )
    # The member list is built while a draft: the Admin approves exactly the list that is called.
    build_members(db, planner, done.campaign_id, pack.rules)
    _move_to(db, done.campaign_id, CampaignStatus.SUBMITTED, planner)
    _move_to(db, done.campaign_id, CampaignStatus.APPROVED, admin_id)
    _move_to(db, done.campaign_id, CampaignStatus.RUNNING, planner)
    _run_rounds(db, pack, done.campaign_id, [30, 27, 24], rng, summary, scripts)
    _close_out_appointments(db, done.campaign_id, coordinator, rng)
    _work_the_worklist(db, done.campaign_id, users, rng, resolve_share=0.85)
    _move_to(db, done.campaign_id, CampaignStatus.COMPLETED, planner)
    done.end_date = today - timedelta(days=20)

    # 2. Running: two weeks of calls up to today, with work in progress.
    live = _new_campaign(
        db,
        coordinator,
        "Retinal Examination Outreach",
        ["Eye"],
        today - timedelta(days=14),
        today + timedelta(days=45),
        daily_limit=12,
    )
    build_members(db, coordinator, live.campaign_id, pack.rules)
    _move_to(db, live.campaign_id, CampaignStatus.SUBMITTED, coordinator)
    _move_to(db, live.campaign_id, CampaignStatus.APPROVED, admin_id)
    _move_to(db, live.campaign_id, CampaignStatus.RUNNING, coordinator)
    _run_rounds(db, pack, live.campaign_id, [13, 10, 8, 6, 4, 2, 0], rng, summary, scripts)
    _flag_wrong_numbers(db, live.campaign_id, coordinator)
    _cancel_one(db, live.campaign_id, coordinator)
    _work_the_worklist(db, live.campaign_id, users, rng, resolve_share=0.35)

    # 3. A draft, created with its member list, waiting for an Admin to approve or reject it.
    draft = _new_campaign(
        db,
        planner,
        "Kidney Screening Outreach",
        ["KED"],
        today + timedelta(days=30),
        today + timedelta(days=90),
        daily_limit=20,
    )
    build_members(db, planner, draft.campaign_id, pack.rules)

    all_ids = [c.campaign_id for c in (done, live, draft)]
    _settle_windows(db, all_ids)
    for campaign in (done, live, draft):
        db.refresh(campaign)
        summary.campaigns[campaign.campaign_name] = campaign.status.value
    add_sample_worklist(db)  # open callbacks and follow-ups, so every worklist tab has work
    db.flush()
    return summary


def describe(db: Session) -> dict[str, int]:
    """Row counts for the demo summary printed by the seed command."""
    tables = {
        "outreach_attempts": OutreachAttempt,
        "conversations": Conversation,
        "conversation_turns": ConversationTurn,
        "call_outcomes": CallOutcome,
        "worklist_items": WorklistItem,
        "appointments": Appointment,
        "campaign_members": CampaignMember,
    }
    counts = {
        name: db.scalar(select(func.count()).select_from(model)) or 0
        for name, model in tables.items()
    }
    counts["open_worklist"] = (
        db.scalar(
            select(func.count())
            .select_from(WorklistItem)
            .where(WorklistItem.status != WorklistStatus.RESOLVED)
        )
        or 0
    )
    counts["escalated_calls"] = (
        db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.outcome_status == OutcomeStatus.ESCALATED)
        )
        or 0
    )
    return counts
