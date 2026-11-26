"""The demo seed builds a believable history that obeys every rule, and runs only once."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.conversation.demo_seed import seed_demo
from app.outreach.enums import AppRole
from app.outreach.models import (
    Appointment,
    CallOutcome,
    Campaign,
    CampaignCareGap,
    Conversation,
    OutreachAttempt,
    WorklistItem,
)
from app.outreach.pack import load_pack
from app.outreach.seed import seed_patients, seed_slots
from tests.conftest import add_user


def _seeded(db: Session) -> None:
    pack = load_pack()
    seed_patients(db, pack)
    seed_slots(db, pack)
    admin = add_user(db, AppRole.ADMIN)
    summary = seed_demo(db, pack, admin.user_id)
    db.commit()
    assert summary is not None
    assert seed_demo(db, pack, admin.user_id) is None  # second run changes nothing


def test_demo_has_one_campaign_per_status_and_every_scenario(db: Session) -> None:
    _seeded(db)
    statuses = [s.value for s in db.scalars(select(Campaign.status))]
    assert sorted(statuses) == ["completed", "draft", "running"]  # one of each, one care gap each
    assert db.scalar(select(func.count()).select_from(CampaignCareGap)) == 3

    primaries = set(db.scalars(select(CallOutcome.outcome_code).where(CallOutcome.is_primary)))
    assert {"APPT_BOOKED", "EMERGENCY_911", "CRISIS_988", "DNC", "TRANSFERRED_HUMAN"} <= primaries
    barriers = {code for code in db.scalars(select(CallOutcome.outcome_code)) if "BARRIER_" in code}
    assert len(barriers) == 6

    appointment_statuses = {s.value for s in db.scalars(select(Appointment.status))}
    assert {"booked", "completed", "no_show", "cancelled"} <= appointment_statuses
    worklist_statuses = {s.value for s in db.scalars(select(WorklistItem.status))}
    assert "claimed" not in worklist_statuses and "open" not in worklist_statuses
    assert worklist_statuses <= {"unassigned", "assigned", "in_progress", "resolved"}
    assigned = db.scalars(select(WorklistItem).where(WorklistItem.claimed_by.is_not(None))).all()
    assert any(item.status.value == "assigned" for item in assigned)  # some still being worked
    # Every item was assigned by the system first (a coordinator may have moved some since).
    assert all(item.assignment_source for item in db.scalars(select(WorklistItem)))


def test_demo_obeys_the_call_rules(db: Session) -> None:
    _seeded(db)
    attempts = db.scalar(select(func.count()).select_from(OutreachAttempt))
    headlines = db.scalar(
        select(func.count()).select_from(CallOutcome).where(CallOutcome.is_primary)
    )
    assert attempts > 100 and headlines == attempts  # exactly one headline per call
    open_conversations = db.scalar(
        select(func.count()).select_from(Conversation).where(Conversation.ended_at.is_(None))
    )
    assert open_conversations == 0
    per_member = db.execute(
        select(func.count())
        .select_from(OutreachAttempt)
        .group_by(OutreachAttempt.campaign_member_id)
    ).scalars()
    assert max(per_member) <= 3  # max_attempts
