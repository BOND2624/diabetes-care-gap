"""The voice agent's calling calendar: hourly slots with a limit, callbacks the agent books for
itself, and makes at the booked time."""

from datetime import UTC, date, datetime, time, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access.system_settings import put_setting
from app.core.database import as_utc
from app.jobs import run_callbacks
from app.outreach.agent_calendar import first_free_hour, hour_start
from app.outreach.batches import AGENT_CALLED_BACK, queue_batch
from app.outreach.enums import WorklistItemType, WorklistStatus
from app.outreach.job_queue import InMemoryJobQueue
from app.outreach.models import OutreachAttempt, WorklistItem
from app.outreach.worklist import create_item
from tests.conftest import API, add_gap, add_member, add_patient, create_campaign_via_api
from tests.scenarios.test_saved_calls import VERIFIED, simulate

Headers = dict[str, str]
MONDAY = date(2030, 1, 7)  # a Monday far ahead, inside the test campaign's dates


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute)).astimezone()


def only_callback(db: Session) -> WorklistItem:
    return db.scalars(
        select(WorklistItem).where(WorklistItem.item_type == WorklistItemType.CALLBACK)
    ).one()


def test_the_calendar_shows_weekday_calling_hours_with_the_hourly_limit(
    client: TestClient, db: Session, staff_headers: Headers, running: dict[str, object]
) -> None:
    item = create_item(
        db, None, running["member"].campaign_member_id, WorklistItemType.CALLBACK, "Call me Tuesday"
    )
    item.callback_at = hour_start(MONDAY + timedelta(days=1), 10)
    db.commit()

    week = client.get(
        f"{API}/agent-calendar", params={"week_start": "2030-01-09"}, headers=staff_headers
    ).json()
    assert week["calls_per_hour"] == 10
    assert week["hours"] == list(range(8, 21))  # Settings window 08:00-21:00
    assert [d["day"] for d in week["days"]] == [str(MONDAY + timedelta(days=i)) for i in range(5)]
    tuesday_ten = week["days"][1]["hours"][2]
    assert tuesday_ten["hour"] == 10
    assert (tuesday_ten["used"], tuesday_ten["free"]) == (1, 9)
    assert tuesday_ten["callbacks"][0]["reason"] == "Call me Tuesday"
    assert tuesday_ten["callbacks"][0]["patient_id"] == running["patient"].patient_id


def test_no_more_calls_than_the_hourly_limit(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    put_setting(db, None, "agent_calls_per_hour", "1")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    for _ in range(2):
        patient = add_patient(db)
        add_gap(db, patient, "Eye")
        add_member(db, campaign_id, patient)
    from app.outreach.campaigns import get_campaign
    from app.outreach.enums import CampaignStatus

    get_campaign(db, campaign_id).status = CampaignStatus.RUNNING
    db.commit()

    result = queue_batch(db, InMemoryJobQueue(), campaign_id, at(MONDAY, 10))
    assert result["queued"] == 1
    assert result["skipped"] == {"agent_hour_full": 1}


def test_the_agent_books_a_callback_into_its_first_free_working_hour(
    db: Session, running: dict[str, object]
) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    booked = as_utc(only_callback(db).callback_at).astimezone()
    assert booked > datetime.now().astimezone()
    assert booked.weekday() < 5 and 8 <= booked.hour < 21 and booked.minute == 0


def test_a_full_hour_sends_the_callback_to_the_next_free_one(
    db: Session, running: dict[str, object]
) -> None:
    put_setting(db, None, "agent_calls_per_hour", "1")
    member_id = running["member"].campaign_member_id
    taken = create_item(db, None, member_id, WorklistItemType.CALLBACK, "First")
    taken.callback_at = hour_start(MONDAY, 8)
    db.commit()
    assert first_free_hour(db, at(MONDAY, 0)) == hour_start(MONDAY, 9)
    # Friday evening: the next free hour is Monday morning (no weekend calls).
    friday = MONDAY + timedelta(days=4)
    assert first_free_hour(db, at(friday, 21)) == hour_start(MONDAY + timedelta(days=7), 8)


def test_a_person_cannot_put_a_callback_into_a_full_hour(
    client: TestClient, db: Session, staff_coordinator_headers: Headers, running: dict[str, object]
) -> None:
    put_setting(db, None, "agent_calls_per_hour", "1")
    member_id = running["member"].campaign_member_id
    taken = create_item(db, None, member_id, WorklistItemType.CALLBACK, "First")
    taken.callback_at = hour_start(MONDAY, 10)
    other = create_item(db, None, member_id, WorklistItemType.CALLBACK, "Second")
    db.commit()

    url = f"{API}/worklist/{other.worklist_item_id}"
    full = client.patch(
        url, json={"callback_at": at(MONDAY, 10, 30).isoformat()}, headers=staff_coordinator_headers
    )
    assert full.json()["error"] == "agent_busy"
    free = client.patch(
        url, json={"callback_at": at(MONDAY, 11).isoformat()}, headers=staff_coordinator_headers
    )
    assert free.status_code == 200


def test_the_agent_makes_the_callback_at_the_booked_time(
    db: Session, running: dict[str, object]
) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    item = only_callback(db)
    calls_before = db.scalar(select(func.count()).select_from(OutreachAttempt))

    # Earlier than booked: nothing happens.
    early = run_callbacks(db, as_utc(item.callback_at) - timedelta(hours=1))
    assert early["callbacks"] == 0

    # At the booked hour the agent calls back, even within the usual 24-hour retry spacing.
    result = run_callbacks(db, as_utc(item.callback_at) + timedelta(minutes=5))
    db.commit()
    assert result == {"callbacks": 1, "processed": 1}
    db.expire_all()
    assert item.status is WorklistStatus.RESOLVED
    assert item.resolution_notes == AGENT_CALLED_BACK
    assert db.scalar(select(func.count()).select_from(OutreachAttempt)) == calls_before + 1


# ---------------------------------------------------------------- 10-minute call slots
def test_the_agent_takes_one_call_per_10_minute_slot_and_checks_its_schedule_first(
    db: Session, running: dict[str, object]
) -> None:
    member_id = running["member"].campaign_member_id
    nine = create_item(db, None, member_id, WorklistItemType.CALLBACK, "At nine")
    nine.callback_at = at(MONDAY, 9).astimezone(UTC)
    db.commit()
    # 09:00 is taken, so the next call goes at 09:10, not in the same slot.
    assert as_utc(first_free_hour(db, at(MONDAY, 9))).astimezone() == at(MONDAY, 9, 10)
    quarter = create_item(db, None, member_id, WorklistItemType.CALLBACK, "Next")
    quarter.callback_at = first_free_hour(db, at(MONDAY, 9))
    db.commit()
    assert as_utc(first_free_hour(db, at(MONDAY, 9))).astimezone() == at(MONDAY, 9, 20)


def test_a_person_cannot_book_a_callback_into_a_slot_the_agent_already_has(
    client: TestClient, db: Session, staff_coordinator_headers: Headers, running: dict[str, object]
) -> None:
    member_id = running["member"].campaign_member_id
    taken = create_item(db, None, member_id, WorklistItemType.CALLBACK, "First")
    taken.callback_at = at(MONDAY, 10).astimezone(UTC)
    other = create_item(db, None, member_id, WorklistItemType.CALLBACK, "Second")
    db.commit()
    url = f"{API}/worklist/{other.worklist_item_id}"
    same = client.patch(
        url, json={"callback_at": at(MONDAY, 10, 5).isoformat()}, headers=staff_coordinator_headers
    )
    assert same.json()["error"] == "agent_busy"  # 10:05 is inside the 10:00 slot
    next_slot = client.patch(
        url, json={"callback_at": at(MONDAY, 10, 10).isoformat()}, headers=staff_coordinator_headers
    )
    assert next_slot.status_code == 200


def test_the_agents_day_lists_every_slot_free_or_with_its_call(
    client: TestClient, db: Session, staff_headers: Headers, running: dict[str, object]
) -> None:
    item = create_item(
        db, None, running["member"].campaign_member_id, WorklistItemType.CALLBACK, "Call at 9"
    )
    item.callback_at = at(MONDAY, 9).astimezone(UTC)
    db.commit()
    day = client.get(
        f"{API}/call-schedule/day", params={"date": MONDAY.isoformat()}, headers=staff_headers
    ).json()
    assert day["slot_minutes"] == 10
    starts = [as_utc(datetime.fromisoformat(s["starts_at"].replace("Z", "+00:00"))).astimezone()
              for s in day["slots"]]
    assert starts[0] == at(MONDAY, 8) and starts[1] == at(MONDAY, 8, 10)  # window 08:00-21:00
    nine = next(s for s, when in zip(day["slots"], starts, strict=True) if when == at(MONDAY, 9))
    assert nine["free"] is False
    assert nine["calls"][0]["patient_id"] == running["patient"].patient_id
    assert all(s["free"] for s in day["slots"] if not s["calls"])
