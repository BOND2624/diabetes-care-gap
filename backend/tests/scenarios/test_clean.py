"""`python -m app.outreach.seed --clean`: campaign data goes; patients, slots, users and settings
stay, with every slot free and every care gap open again."""

from datetime import date, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.models import AppUser, AuditEvent
from app.outreach import seed, worklist
from app.outreach.clean import clean_campaign_data
from app.outreach.enums import CareGapStatus, SlotStatus, WorklistItemType
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CallOutcome,
    Campaign,
    CampaignCareGap,
    CampaignMember,
    Conversation,
    ConversationTurn,
    OutreachAttempt,
    Patient,
    PatientCareGap,
    WorklistItem,
)
from tests.conftest import create_campaign_via_api, selectable_patient_ids
from tests.scenarios.test_saved_calls import VERIFIED, running, simulate  # noqa: F401

Headers = dict[str, str]
BOOKING = (*VERIFIED, "yes", "no", "yes", "no problems", "the first one", "yes")
CAMPAIGN_DATA = (
    Campaign,
    CampaignCareGap,
    CampaignMember,
    OutreachAttempt,
    Conversation,
    ConversationTurn,
    CallOutcome,
    WorklistItem,
    Appointment,
)


def count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def free_slot(db: Session, hour: int) -> AppointmentSlot:
    slot = AppointmentSlot(
        appointment_date=date(2030, 1, 10),
        start_time=time(hour, 0),
        end_time=time(hour, 30),
        provider_name="Dr. Chen",
        location="Northside Primary Care, 45 Oak Avenue",
        service="eye_exam",  # the Eye care gap's own slots
    )
    db.add(slot)
    db.commit()
    return slot


@pytest.fixture
def campaign_history(db: Session, running: dict[str, object]) -> dict[str, object]:  # noqa: F811
    """A running campaign with a booked call, a second call and a worklist item."""
    booked_slot = free_slot(db, 9)
    spare_slot = free_slot(db, 10)
    simulate(db, running, BOOKING)
    simulate(db, running, (*VERIFIED, "call me later tomorrow at 5 pm"))
    worklist.create_item(
        db, None, running["member"].campaign_member_id, WorklistItemType.FOLLOW_UP, "Check in"
    )
    db.commit()
    return {**running, "booked_slot": booked_slot, "spare_slot": spare_slot}


def test_clean_removes_campaign_data_and_keeps_patients_slots_and_users(
    db: Session, campaign_history: dict[str, object]
) -> None:
    for model in CAMPAIGN_DATA:
        assert count(db, model) > 0, f"the fixture should have made {model.__tablename__}"
    db.expire_all()
    assert db.get(AppointmentSlot, campaign_history["booked_slot"].slot_id).slot_status is (
        SlotStatus.BOOKED
    )
    gap = db.get(PatientCareGap, campaign_history["gap"].care_gap_id)
    assert gap.status is CareGapStatus.APPOINTMENT_PENDING
    users, patients, slots = count(db, AppUser), count(db, Patient), count(db, AppointmentSlot)

    counts = clean_campaign_data(db)
    db.commit()

    for model in CAMPAIGN_DATA:
        assert count(db, model) == 0, model.__tablename__
    assert (count(db, AppUser), count(db, Patient), count(db, AppointmentSlot)) == (
        users,
        patients,
        slots,
    )
    db.expire_all()
    statuses = set(db.scalars(select(AppointmentSlot.slot_status)))
    assert statuses == {SlotStatus.AVAILABLE}
    assert set(db.scalars(select(PatientCareGap.status))) == {CareGapStatus.OPEN}
    assert counts["campaigns"] == 1 and counts["appointments"] == 1
    assert counts["slots_freed"] == 1 and counts["care_gaps_reopened"] == 1
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action_type == "seed.clean")).all()
    assert "campaigns: 1" in event.change_description


def test_after_cleaning_a_new_campaign_can_be_run_on_the_same_patients(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    campaign_history: dict[str, object],
) -> None:
    clean_campaign_data(db)
    db.commit()
    kept = campaign_history["patient"].patient_id
    # The kept patient's care gap is open again, so a new campaign can select them.
    assert kept in selectable_patient_ids(client, coordinator_headers, "Eye")
    create_campaign_via_api(client, coordinator_headers, patient_ids=[kept])
    members = db.scalars(select(CampaignMember.patient_id)).all()
    assert members == [kept]


def test_the_command_asks_first_and_refuses_without_a_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ran: list[bool] = []
    monkeypatch.setattr("app.outreach.clean.clean_campaign_data", lambda db: ran.append(True))

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit):
        seed.clean(confirmed=False)
    assert "add --yes" in capsys.readouterr().out and ran == []

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    seed.clean(confirmed=False)
    assert "Nothing was changed" in capsys.readouterr().out and ran == []
