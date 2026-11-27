"""The realtime agent knows what is open before it asks about times, and speaks every time on
the clinic's clock (the server's), so the time it says is the time the app books."""

import time as system_time
from collections.abc import Iterator
from datetime import date, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.live import service as live
from app.core.config import Settings
from app.core.database import as_utc
from app.outreach.models import Appointment, AppointmentSlot
from app.voice_agent.config import clinic_timezone
from tests.scenarios.test_chat import ASK_DOB, PURPOSE, VERIFY, say, start, use_fake_model
from tests.voice_agent.fakes import Say, Tool

Headers = dict[str, str]
DAY = date(2030, 1, 10)  # a Thursday inside the test campaign's dates


@pytest.fixture(autouse=True)
def no_live_calls_left() -> Iterator[None]:
    live._calls.clear()
    live.use_engine_factory(None)
    yield
    live._calls.clear()
    live.use_engine_factory(None)


def _reset_c_clock(windows_tz: str) -> None:
    """Point the C library's local clock (what datetime.astimezone() reads) at `windows_tz`.

    Linux and macOS have time.tzset(), which reads the TZ variable. Windows Python has no tzset,
    so the C runtime's own _tzset is called, with TZ in its Windows form (e.g. "IST-5:30"); an
    empty value goes back to the zone set in Windows."""
    import ctypes

    crt = ctypes.CDLL("ucrtbase")
    crt._wputenv_s(ctypes.c_wchar_p("TZ"), ctypes.c_wchar_p(windows_tz))
    crt._tzset()


@pytest.fixture
def server_in_india(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The server's clock on India time (UTC+5:30), as on a laptop in India."""
    monkeypatch.setenv("TZ", "Asia/Kolkata")  # the zone's name, as the app looks it up
    if hasattr(system_time, "tzset"):
        system_time.tzset()
    else:
        _reset_c_clock("IST-5:30")
    yield
    monkeypatch.undo()
    if hasattr(system_time, "tzset"):
        system_time.tzset()
    else:
        _reset_c_clock("")


def slot_at(db: Session, hour: int) -> str:
    slot = AppointmentSlot(
        appointment_date=DAY,
        start_time=time(hour, 0),
        end_time=time(hour, 30),
        provider_name="Dr. Chen",
        location="Northside Primary Care, 45 Oak Avenue",
        service="eye_exam",
    )
    db.add(slot)
    db.commit()
    return slot.slot_id


def look_up_slots(  # noqa: ANN201
    client: TestClient, headers: Headers, running: dict[str, object], day: date | None = None
):
    arguments = {"date": day.isoformat()} if day else {}
    model = use_fake_model(
        [ASK_DOB, VERIFY, PURPOSE, [Tool("find_appointment_slots", arguments)], [Say("Okay.")]]
    )
    conversation_id = start(client, headers, running)["conversation_id"]
    reply = {}
    for line in ["Yes", "May 17th 1960", "Sure, book me in"]:
        reply = say(client, headers, conversation_id, line)
    return model.tool_results[-1], reply


def test_the_agent_offers_the_next_two_dates_with_how_busy_they_are_not_a_part_of_the_day(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    slot_at(db, 9)
    slot_at(db, 14)
    later = AppointmentSlot(
        appointment_date=date(2030, 1, 11), start_time=time(9, 0), end_time=time(9, 30),
        provider_name="Dr. Chen", location="Northside Primary Care, 45 Oak Avenue",
        service="eye_exam",
    )
    db.add(later)
    db.commit()
    found, reply = look_up_slots(client, coordinator_headers, running)
    # How busy each day is, in words: the agent never reads out a number of slots.
    assert found["dates"] == [
        {"date": "2030-01-10", "spoken": "Thursday the 10th", "availability": "a few times"},
        {"date": "2030-01-11", "spoken": "Friday the 11th", "availability": "just one time left"},
    ]
    assert "morning" not in found["next"].lower().replace("mornings or afternoons", "")
    assert "never ask about mornings or afternoons" in found["next"]
    assert found["say"] == (
        "The next open days are Thursday the 10th and Friday the 11th. Which one works for you?"
    )
    assert [c["label"] for c in reply["choices"]] == ["10 Jan: 2 slots", "11 Jan: 1 slot"]


def test_with_a_date_the_agent_gets_that_days_times_and_must_confirm_before_booking(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    slot_at(db, 9)
    slot_at(db, 14)
    found, reply = look_up_slots(client, coordinator_headers, running, DAY)
    assert [option["time"] for option in found["options"]] == ["9:00 AM", "2:00 PM"]
    first = found["options"][0]["description"]
    assert first.startswith("Thursday, January 10th at 9 in the morning")
    assert "confirm" in found["next"]
    assert [c["label"] for c in reply["choices"]] == ["9:00 AM", "2:00 PM"]


def test_the_time_the_agent_says_is_the_time_that_is_booked_on_a_server_in_india(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    server_in_india: None,
) -> None:
    nine = slot_at(db, 9)
    model = use_fake_model(
        [
            ASK_DOB,
            VERIFY,
            PURPOSE,
            [Tool("find_appointment_slots", {"date": DAY.isoformat()})],
            [Say("I've got Thursday the tenth at nine in the morning. Does that work?")],
            [Tool("book_appointment", {"slot_id": nine})],
            [
                Say("You're all set for Thursday, January 10th at 9 in the morning. Bye now!"),
                Tool("end_call"),
            ],
        ]
    )
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in ["Yes", "May 17th 1960", "Sure, book me in", "Yes, that works"]:
        say(client, coordinator_headers, conversation_id, line)

    [found] = [result for result in model.tool_results if "options" in result]
    [booked] = [result for result in model.tool_results if result.get("booked")]
    [offer] = found["options"]
    assert "at 9 in the morning" in offer["description"]
    assert "at 9 in the morning" in booked["description"]
    [appointment] = db.scalars(select(Appointment)).all()
    assert appointment.slot_id == nine
    starts = as_utc(appointment.appointment_start).astimezone()
    assert (starts.date(), starts.hour, starts.minute) == (DAY, 9, 0)


def test_a_clinic_timezone_that_disagrees_with_the_servers_clock_is_not_used(
    server_in_india: None,
) -> None:
    assert clinic_timezone(Settings(clinic_timezone="")) == "Asia/Kolkata"
    assert clinic_timezone(Settings(clinic_timezone="Asia/Kolkata")) == "Asia/Kolkata"
    # New York would make the agent read 9:00 as 10:30 the night before.
    assert clinic_timezone(Settings(clinic_timezone="America/New_York")) == "Asia/Kolkata"


def test_without_a_known_zone_name_the_agent_still_speaks_the_servers_clock(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    server_in_india: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As on Windows or macOS, where the server's zone has no name the app can find: before, the
    agent fell back to UTC and offered this 9:00 slot as "3:30"."""
    from app.voice_agent import zones

    monkeypatch.setattr(zones, "_system_zone_names", lambda: [])
    assert clinic_timezone(Settings(clinic_timezone="")) == zones.LOCAL
    slot_at(db, 9)
    found, _ = look_up_slots(client, coordinator_headers, running, DAY)
    [offer] = found["options"]
    assert offer["description"].startswith("Thursday, January 10th at 9 in the morning")
