"""The Chat screen end to end: every message goes through the agent and lands in the shared tables
at once, so the Worklist, Conversations, Appointments and campaign screens see it."""

from collections.abc import Iterator
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.conversation.live import service as live
from app.conversation.live.realtime_engine import RealtimeEngine, callback_hours
from app.core.database import as_utc
from app.outreach.enums import (
    CareGapStatus,
    OutcomeStatus,
    WorkflowStatus,
    WorklistItemType,
    WorklistStatus,
)
from app.outreach.models import (
    Appointment,
    CallOutcome,
    CampaignMember,
    Conversation,
    OutreachAttempt,
    PatientCareGap,
    WorklistItem,
)
from app.voice_agent.config import agent_settings
from tests.conftest import API, add_slot
from tests.voice_agent.fakes import FailingConnector, FakeRealtimeModel, Say, Tool

Headers = dict[str, str]
# Patients from add_patient: born 1960-05-17, ZIP 10001.
IDENTITY = ["yes this is me", "1960-05-17 and 10001"]
TO_SLOTS = [*IDENTITY, "yes", "no", "yes", "no problems"]


@pytest.fixture(autouse=True)
def no_live_calls_left() -> Iterator[None]:
    live._calls.clear()
    live.use_engine_factory(None)
    yield
    live._calls.clear()
    live.use_engine_factory(None)


def member_id(running: dict[str, object]) -> str:
    return running["member"].campaign_member_id  # type: ignore[attr-defined]


def start(client: TestClient, headers: Headers, running: dict[str, object]) -> dict:
    response = client.post(
        f"{API}/chat/threads/{member_id(running)}/conversations", headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def say(client: TestClient, headers: Headers, conversation_id: str, text: str) -> dict:
    response = client.post(
        f"{API}/chat/conversations/{conversation_id}/messages", json={"text": text}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def count(db: Session, model: type, *where: object) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


# ---------------------------------------------------------------- the approved-script engine
def test_threads_list_the_campaigns_patients(
    client: TestClient, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    rows = client.get(
        f"{API}/chat/threads", params={"campaign_id": running["campaign_id"]},
        headers=coordinator_headers,
    ).json()
    assert [(r["patient_id"], r["can_chat"]) for r in rows] == [
        (running["patient"].patient_id, True)  # type: ignore[attr-defined]
    ]


def test_starting_a_chat_is_a_real_call_saved_from_the_first_line(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    started = start(client, coordinator_headers, running)
    assert "Alex" in started["replies"][0]  # the agent speaks first, greeting the patient
    assert started["ended"] is False
    conversation = db.get(Conversation, started["conversation_id"])
    assert conversation.channel == "chat" and conversation.agent_engine == "scripted"
    assert conversation.ended_at is None
    thread = started["thread"]
    assert thread["live_conversation_id"] == started["conversation_id"]
    assert thread["member_status"] == "in_conversation"
    assert len(thread["conversations"][0]["turns"]) == 1  # the greeting, saved already

    again = start(client, coordinator_headers, running)  # continue, not a second call
    assert again["conversation_id"] == started["conversation_id"]
    assert count(db, OutreachAttempt) == 1


def test_a_clinical_question_reaches_the_worklist_before_the_chat_ends(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in IDENTITY:
        say(client, coordinator_headers, conversation_id, line)
    reply = say(client, coordinator_headers, conversation_id, "is my blood sugar of 300 bad?")
    assert reply["ended"] is False and reply["waiting_for_person"] is True

    # Still live, and already everywhere: worklist, member paused, flagged transcript line.
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.ESCALATION
    assert item.source_conversation_id == conversation_id
    assert running["member"].workflow_status is WorkflowStatus.PAUSED  # type: ignore[attr-defined]
    worklist = client.get(f"{API}/worklist", headers=coordinator_headers).json()
    assert worklist["total"] == 1
    turns = reply["thread"]["conversations"][-1]["turns"]
    flagged = [t for t in turns if t["safety_flag"] != "none"]
    assert flagged[0]["safety_flag"] == "clinical"

    ended = client.post(
        f"{API}/chat/conversations/{conversation_id}/end", headers=coordinator_headers
    ).json()
    assert ended["ended"] is True
    conversation = db.get(Conversation, conversation_id)
    assert conversation.outcome_status is OutcomeStatus.ESCALATED and conversation.ended_at
    assert ended["thread"]["can_chat"] is False  # a person handles the patient first
    assert "worklist" in ended["thread"]["why_not"].lower()
    listed = client.get(f"{API}/conversations", headers=coordinator_headers).json()
    assert listed["items"][0]["conversation_id"] == conversation_id

    # Open Chat from that Worklist item: the person handling it continues the conversation...
    url = f"{API}/chat/threads/{member_id(running)}"
    from_item = {"worklist_item_id": item.worklist_item_id}
    thread = client.get(url, params=from_item, headers=coordinator_headers).json()
    assert thread["can_chat"] is True and thread["why_not"] is None
    again = client.post(f"{url}/conversations", params=from_item, headers=coordinator_headers)
    assert again.status_code == 201, again.text
    assert again.json()["replies"]  # the agent speaks first
    # ...and the item stays open until that person resolves it.
    db.expire_all()
    assert db.get(WorklistItem, item.worklist_item_id).status is not WorklistStatus.RESOLVED


def add_slots(db: Session, plan: dict[int, tuple[int, ...]]) -> None:
    """Free slots on days from tomorrow: {days from tomorrow: (hours,)}."""
    from datetime import time, timedelta

    from app.core.database import utc_now
    from app.outreach.models import AppointmentSlot

    tomorrow = utc_now().astimezone().date() + timedelta(days=1)
    for offset, hours in plan.items():
        for hour in hours:
            db.add(
                AppointmentSlot(
                    appointment_date=tomorrow + timedelta(days=offset),
                    start_time=time(hour, 0),
                    end_time=time(hour, 30),
                    provider_name="Dr. Chen",
                    location="Northside Primary Care, 45 Oak Avenue",
                    service="eye_exam",
                )
            )
    db.commit()


def to_dates(client: TestClient, headers: Headers, running: dict[str, object]) -> tuple[str, dict]:
    conversation_id = start(client, headers, running)["conversation_id"]
    reply: dict = {}
    for line in TO_SLOTS:
        reply = say(client, headers, conversation_id, line)
    return conversation_id, reply


def test_booking_in_chat_offers_dates_then_times_then_asks_to_confirm(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    add_slots(db, {0: (10, 14, 16), 1: (9, 11), 2: (9,)})
    conversation_id, offer = to_dates(client, coordinator_headers, running)

    # The next two dates, how busy each is in words (counts on the buttons), never "morning or
    # afternoon?".
    [line] = offer["replies"]
    assert line.startswith("The next days with free times are ")
    assert "(a few times)" in line and "slots" not in line
    assert "morning" not in line.lower() and "afternoon" not in line.lower()
    dates = offer["choices"]
    assert [c["kind"] for c in dates] == ["date", "date"]
    assert dates[0]["label"].endswith(": 3 slots") and dates[1]["label"].endswith(": 2 slots")
    assert offer["thread"]["choices"] == dates  # still there after a page refresh

    times = say(client, coordinator_headers, conversation_id, dates[0]["value"])
    assert [c["label"] for c in times["choices"]] == ["10:00 AM", "2:00 PM", "4:00 PM"]
    # The times are the buttons: the line does not read them all out.
    day = dates[0]["value"]
    assert times["replies"] == [f"Here are the free times on {day}. Which one would you like?"]

    confirm = say(client, coordinator_headers, conversation_id, "2:00 PM")
    assert confirm["replies"] == [
        f"You selected {dates[0]['value']} at 2:00 PM. Shall I confirm this booking?"
    ]
    assert [c["label"] for c in confirm["choices"]] == ["Confirm Booking", "Choose Another Slot"]
    assert count(db, Appointment) == 0  # nothing is booked before the explicit yes

    done = say(client, coordinator_headers, conversation_id, confirm["choices"][0]["value"])
    assert done["ended"] is True and done["choices"] == []
    [appointment] = db.scalars(select(Appointment)).all()
    assert appointment.confirmation_id in done["replies"][0]
    assert "at 2:00 PM" in done["replies"][0]
    gap = db.get(PatientCareGap, running["gap"].care_gap_id)  # type: ignore[attr-defined]
    assert gap.status is CareGapStatus.APPOINTMENT_PENDING
    thread = done["thread"]
    booked = thread["appointments"][0]
    assert booked["booked_in_conversation_id"] == conversation_id and "location" not in booked
    assert thread["conversations"][-1]["outcome_status"] == "appointment_scheduled"
    assert thread["live_conversation_id"] is None


def test_choose_another_slot_goes_back_to_the_dates(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    add_slots(db, {0: (10,), 1: (9,)})
    conversation_id, offer = to_dates(client, coordinator_headers, running)
    say(client, coordinator_headers, conversation_id, "the second one")
    confirm = say(client, coordinator_headers, conversation_id, "9")
    assert "9:00 AM" in confirm["replies"][0]
    again = say(client, coordinator_headers, conversation_id, "Choose another slot")
    assert again["replies"][0].startswith("The next days with free times are ")
    assert [c["kind"] for c in again["choices"]] == ["date", "date"]
    unclear = say(client, coordinator_headers, conversation_id, "hmm, not sure")
    assert unclear["replies"][0].startswith("Sorry, which day would you like")
    assert count(db, Appointment) == 0


def test_a_slot_taken_meanwhile_is_rechecked_and_new_dates_are_offered(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    from app.outreach.enums import SlotStatus
    from app.outreach.models import AppointmentSlot

    add_slots(db, {0: (10,), 1: (9,)})
    conversation_id, offer = to_dates(client, coordinator_headers, running)
    say(client, coordinator_headers, conversation_id, offer["choices"][0]["value"])
    say(client, coordinator_headers, conversation_id, "10:00 AM")
    # Someone else books that time before the patient confirms.
    for slot in db.scalars(select(AppointmentSlot)):
        if slot.start_time.hour == 10:
            slot.slot_status = SlotStatus.BOOKED
    db.commit()
    retry = say(client, coordinator_headers, conversation_id, "Yes, confirm the booking")
    assert retry["ended"] is False and count(db, Appointment) == 0
    assert "just taken" in retry["replies"][0]
    assert len(retry["choices"]) == 1  # only the day that still has a free slot


def test_a_callback_without_a_time_is_chosen_from_free_call_times(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in IDENTITY:
        say(client, coordinator_headers, conversation_id, line)
    days = say(client, coordinator_headers, conversation_id, "I'm busy, call me later")
    assert days["ended"] is False
    assert days["replies"][0].startswith("Of course. I can call you back on: ")
    assert [c["kind"] for c in days["choices"]] == ["call_date", "call_date"]
    times = say(client, coordinator_headers, conversation_id, days["choices"][1]["value"])
    assert all(c["kind"] == "call_time" for c in times["choices"])
    chosen = times["choices"][0]
    done = say(client, coordinator_headers, conversation_id, chosen["value"])
    assert done["ended"] is True
    assert done["replies"][0].startswith("Thank you. We'll call you back on ")
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.CALLBACK
    called_at = as_utc(item.callback_at).astimezone()
    assert called_at.strftime("%I:%M %p").lstrip("0") == chosen["value"]


def _agent_words(reply: dict) -> str:
    turns = reply["thread"]["conversations"][-1]["turns"]
    return " ".join(turn["agent_utterance"] or "" for turn in turns).lower()


@pytest.mark.parametrize(
    "before",
    [
        [],  # at the greeting: "Am I speaking with ...?"
        ["yes this is me"],  # when asked for the date of birth
    ],
    ids=["at_the_greeting", "when_asked_for_the_date_of_birth"],
)
def test_a_patient_who_does_not_want_to_talk_is_offered_callback_times_without_the_date_of_birth(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    before: list[str],
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in before:
        say(client, coordinator_headers, conversation_id, line)
    days = say(client, coordinator_headers, conversation_id, "I'm busy, I don't want to talk now")

    # Straight to callback days from the agent's call calendar: no date of birth asked.
    assert days["ended"] is False
    assert days["replies"][0].startswith("Of course. I can call you back on: ")
    assert [c["kind"] for c in days["choices"]] == ["call_date", "call_date"]
    times = say(client, coordinator_headers, conversation_id, days["choices"][0]["value"])
    assert times["choices"] and all(c["kind"] == "call_time" for c in times["choices"])
    done = say(client, coordinator_headers, conversation_id, times["choices"][0]["value"])
    assert done["ended"] is True
    assert done["replies"][0].startswith("Thank you. We'll call you back on ")

    # Nobody was verified, and the agent never said why it called.
    spoken = _agent_words(done)
    asked_for_dob = spoken.count("date of birth")
    assert asked_for_dob == len(before)  # only the one asked before they said "not now"
    for revealing in ("eye", "diabetes", "exam", "test", "appointment", "due for"):
        assert revealing not in spoken, revealing
    conversation = db.get(Conversation, conversation_id)
    assert conversation.verification_passed_at is None
    assert conversation.outcome_status is OutcomeStatus.CALLBACK_REQUESTED
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.CALLBACK and item.callback_at is not None


def test_a_callback_goes_in_the_agents_calendar_and_the_next_chat_is_that_callback(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in IDENTITY:
        say(client, coordinator_headers, conversation_id, line)
    later = "I'm busy, call me later tomorrow at 5 pm"
    reply = say(client, coordinator_headers, conversation_id, later)
    assert reply["ended"] is True
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.CALLBACK and item.callback_at is not None
    assert reply["thread"]["can_chat"] is True  # paused for a callback: talking now IS the callback

    second = start(client, coordinator_headers, running)
    assert second["conversation_id"] != conversation_id
    db.refresh(item)
    assert item.status is WorklistStatus.RESOLVED
    assert len(second["thread"]["conversations"]) == 2  # one thread per patient


def test_opting_out_in_chat_closes_the_patient_so_nobody_contacts_them_again(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    reply = say(client, coordinator_headers, conversation_id, "stop calling me")
    assert reply["ended"] is True
    member = db.get(CampaignMember, member_id(running))
    db.refresh(member)
    assert member.workflow_status is WorkflowStatus.CLOSED
    assert reply["thread"]["can_chat"] is False
    blocked = client.post(
        f"{API}/chat/threads/{member_id(running)}/conversations", headers=coordinator_headers
    )
    assert blocked.status_code == 409 and blocked.json()["error"] == "workflow_closed"


def test_hanging_up_early_goes_back_to_the_retry_queue(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    ended = client.post(
        f"{API}/chat/conversations/{conversation_id}/end", headers=coordinator_headers
    ).json()
    assert ended["thread"]["conversations"][-1]["outcome_status"] == "unreachable"
    codes = set(db.scalars(select(CallOutcome.outcome_code)))
    assert codes == {"CALL_DROPPED_PENDING"}
    assert running["member"].workflow_status is WorkflowStatus.OPEN  # type: ignore[attr-defined]
    again = client.post(
        f"{API}/chat/conversations/{conversation_id}/messages", json={"text": "hello"},
        headers=coordinator_headers,
    )
    assert again.status_code == 409


def test_a_chat_interrupted_by_a_restart_is_closed_when_its_thread_is_opened(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    live._calls.clear()  # the server restarted: the live agent is gone
    thread = client.get(
        f"{API}/chat/threads/{member_id(running)}", headers=coordinator_headers
    ).json()
    assert thread["live_conversation_id"] is None
    conversation = db.get(Conversation, conversation_id)
    assert conversation.ended_at is not None and "interrupted" in conversation.summary
    assert thread["can_chat"] is True


def test_staff_cannot_chat_without_an_open_item_assigned_to_them(
    client: TestClient, db: Session, staff_headers: Headers, running: dict[str, object]
) -> None:
    url = f"{API}/chat/threads/{member_id(running)}"
    assert client.post(f"{url}/conversations", headers=staff_headers).status_code == 403
    assert client.get(url, headers=staff_headers).status_code == 403
    # Nor the campaign's whole patient list.
    listed = client.get(
        f"{API}/chat/threads", params={"campaign_id": running["campaign_id"]}, headers=staff_headers
    )
    assert listed.status_code == 403


def test_open_chat_from_the_worklist_lets_the_assigned_person_continue(
    client: TestClient,
    db: Session,
    staff_headers: Headers,
    staff_coordinator_headers: Headers,
    running: dict[str, object],
) -> None:
    from app.core.security import decode_token
    from app.outreach.worklist import create_item

    staff_id = decode_token(staff_headers["Authorization"].split()[1])["sub"]
    item = create_item(db, None, member_id(running), WorklistItemType.CALLBACK, "Call me Monday")
    db.commit()
    url = f"{API}/chat/threads/{member_id(running)}"

    # A Staff Coordinator handles any open item: they may chat straight away.
    assert client.get(url, headers=staff_coordinator_headers).status_code == 200
    # Staff only once the item is theirs.
    item.claimed_by = None
    db.commit()
    assert client.get(url, headers=staff_headers).status_code == 403
    item.claimed_by = staff_id
    db.commit()
    assert client.get(url, headers=staff_headers).status_code == 200
    started = start(client, staff_headers, running)
    assert started["replies"]  # the agent speaks first, as on any call
    # Once the item is resolved, the conversation is no longer theirs to continue.
    item.status = WorklistStatus.RESOLVED
    db.commit()
    assert client.get(url, headers=staff_headers).status_code == 403


# ---------------------------------------------------------------- the realtime voice agent
ASK_DOB = [Say("Thank you. To protect your privacy, could you tell me your date of birth?")]
VERIFY = [Tool("verify_identity", {"date_of_birth": "May 17th 1960"})]
PURPOSE = [Say("Thanks Alex. You may be due for a diabetic eye exam. Got a minute?")]


def use_fake_model(script: list[list]) -> FakeRealtimeModel:
    model = FakeRealtimeModel(script)

    def make(db: Session, context):  # noqa: ANN001, ANN202
        settings = agent_settings()
        return RealtimeEngine(context, settings, callback_hours(db, settings.timezone),
                              connector=model.connector())

    live.use_engine_factory(make)
    return model


def test_realtime_agent_clinical_question_gets_the_nurse_line_and_the_call_goes_on(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([
        ASK_DOB, VERIFY, PURPOSE,
        # The code answered the medical question itself: the model's next reply is to "goodbye".
        [Say("Okay. Thanks so much, Alex. Take care, goodbye."), Tool("end_call")],
    ])
    started = start(client, coordinator_headers, running)
    conversation_id = started["conversation_id"]
    assert db.get(Conversation, conversation_id).agent_engine == "realtime"
    assert started["replies"]  # the greeting
    say(client, coordinator_headers, conversation_id, "Yes, speaking")
    verified = say(client, coordinator_headers, conversation_id, "May 17th 1960")
    assert verified["thread"]["conversations"][-1]["verified"] is True
    answered = say(client, coordinator_headers, conversation_id, "is my blood sugar of 300 bad")
    assert answered["ended"] is False
    assert answered["replies"] == [
        "That's a good question for a nurse. I can't give medical advice, but a nurse from your "
        "care team will call you back about it. Got a minute?"
    ]
    last = say(client, coordinator_headers, conversation_id, "no thanks, goodbye")
    assert last["ended"] is True

    conversation = db.get(Conversation, conversation_id)
    assert conversation.outcome_status is OutcomeStatus.ESCALATED
    assert conversation.prompt_tokens and conversation.tokens_estimated is False
    codes = {o.outcome_code: o.is_primary for o in db.scalars(select(CallOutcome))}
    assert codes == {"ESCALATE_NURSE": False, "CLINICAL_ESCALATED": True}
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.ESCALATION
    turns = last["thread"]["conversations"][-1]["turns"]
    assert [t["safety_flag"] for t in turns][-2:] == ["clinical", "none"]
    assert "1960" not in " ".join(t["patient_utterance"] or "" for t in turns)  # DOB redacted


def test_realtime_agent_books_through_the_apps_slots(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    slot = add_slot(db)  # Thursday 10 January 2030, 10:00
    use_fake_model([
        ASK_DOB, VERIFY, PURPOSE,
        [Tool("find_appointment_slots")],
        [Say("The next open date is 10 January, with one slot. Does that date work?")],
        [Tool("find_appointment_slots", {"date": "2030-01-10"})],
        [Say("On 10 January I have 10:00 AM. Would you like it?")],
        [Say("You selected 10 January at 10:00 AM. Shall I confirm the booking?")],
        [Tool("book_appointment", {"slot_id": slot.slot_id})],
        [Say("You're booked for Thursday, January 10 at 10:00 AM. Goodbye!"),
         Tool("end_call")],
    ])
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in ["Yes", "May 17th 1960"]:
        say(client, coordinator_headers, conversation_id, line)
    dates = say(client, coordinator_headers, conversation_id, "Sure, book me in")
    assert [c["value"] for c in dates["choices"]] == ["10 January"]
    times = say(client, coordinator_headers, conversation_id, "10 January")
    assert [c["value"] for c in times["choices"]] == ["10:00 AM"]
    confirm = say(client, coordinator_headers, conversation_id, "10:00 AM")
    assert [c["label"] for c in confirm["choices"]] == ["Confirm Booking", "Choose Another Slot"]
    assert db.scalars(select(Appointment)).all() == []  # not before the patient confirms
    done = say(client, coordinator_headers, conversation_id, "Yes, confirm the booking")
    assert done["ended"] is True
    [appointment] = db.scalars(select(Appointment)).all()
    assert appointment.slot_id == slot.slot_id
    assert appointment.booked_in_conversation_id == conversation_id
    conversation = db.get(Conversation, conversation_id)
    assert conversation.outcome_status is OutcomeStatus.APPOINTMENT_SCHEDULED
    assert running["member"].workflow_status is WorkflowStatus.PAUSED  # type: ignore[attr-defined]


def test_realtime_agent_callback_uses_the_time_the_patient_asked_for(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([
        ASK_DOB, VERIFY, PURPOSE,
        [Tool("request_callback", {"preferred_time": "Monday at 2 pm"})],
        [Say("I'll call you back on Monday at 2 PM. Goodbye."), Tool("end_call")],
    ])
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in ["Yes", "May 17th 1960"]:
        say(client, coordinator_headers, conversation_id, line)
    done = say(client, coordinator_headers, conversation_id, "Not now, call me Monday at 2 pm")
    assert done["ended"] is True
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.CALLBACK
    asked = as_utc(item.callback_at).astimezone()  # stored as UTC; read on the clinic's clock
    assert isinstance(asked, datetime) and asked.weekday() == 0 and asked.hour == 14
    assert db.get(Conversation, conversation_id).outcome_status is OutcomeStatus.CALLBACK_REQUESTED


def test_realtime_model_unreachable_fails_safe(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    def make(db: Session, context):  # noqa: ANN001, ANN202
        settings = agent_settings()
        return RealtimeEngine(context, settings, callback_hours(db, settings.timezone),
                              connector=FailingConnector())

    live.use_engine_factory(make)
    started = start(client, coordinator_headers, running)
    assert started["ended"] is True
    conversation = db.get(Conversation, started["conversation_id"])
    assert conversation.outcome_status is OutcomeStatus.ESCALATED
    assert count(db, WorklistItem) == 1  # a person calls back


# ---------------------------------------------------------------- the call's time limit
def _rewind(conversation_id: str, minutes: float) -> None:
    """Pretend the live conversation started `minutes` ago."""
    from datetime import timedelta

    engine = live._calls[conversation_id].engine
    engine.started_at = engine.started_at - timedelta(minutes=minutes)


def test_the_agent_warns_once_at_seven_minutes(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    say(client, coordinator_headers, conversation_id, IDENTITY[0])
    _rewind(conversation_id, 7.5)
    warned = say(client, coordinator_headers, conversation_id, IDENTITY[1])
    warning = "Just so you know, we have about 2 minutes left on this call."
    assert warned["replies"][0].endswith(warning)
    saved = warned["thread"]["conversations"][-1]["turns"][-1]["agent_utterance"]
    assert saved.endswith("minutes left on this call.")  # in the transcript too
    again = say(client, coordinator_headers, conversation_id, "yes")
    assert "minutes left" not in again["replies"][0]  # only once


def test_at_ten_minutes_the_agent_stops_and_a_person_calls_back_at_the_chosen_time(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    from app.outreach.batches import queue_due_callbacks
    from app.outreach.job_queue import InMemoryJobQueue

    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in IDENTITY:
        say(client, coordinator_headers, conversation_id, line)
    _rewind(conversation_id, 10.5)
    stop = say(client, coordinator_headers, conversation_id, "yes")
    assert stop["replies"][0].startswith("I'm sorry, I can't hold the line any longer.")
    assert [c["kind"] for c in stop["choices"]] == ["call_date", "call_date"]
    # The day's real number of free 10-minute call slots (08:00-21:00: 78), not the 8 buttons.
    import re

    label = stop["choices"][0]["label"]
    free = int(re.search(r"(\d+) free call slots", label).group(1))  # type: ignore[union-attr]
    times = say(client, coordinator_headers, conversation_id, stop["choices"][0]["value"])
    assert len(times["choices"]) == min(free, 8)  # the first 8 free times as buttons
    assert free > 8
    done = say(client, coordinator_headers, conversation_id, times["choices"][0]["value"])
    assert done["ended"] is True
    assert done["replies"][0].startswith("Thank you. Someone from our care team will call you on ")

    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.CALLBACK and item.callback_at is not None
    assert item.reason.startswith("Call time limit reached")
    primary = db.scalars(select(CallOutcome).where(CallOutcome.is_primary)).one()
    assert primary.outcome_code == "HUMAN_CALLBACK_SCHEDULED"
    # When that time comes, the agent leaves the call to a person.
    assert queue_due_callbacks(db, InMemoryJobQueue(), as_utc(item.callback_at), room=10) == 0


def test_at_the_time_limit_the_admin_gets_an_email_saved_to_the_outbox_without_mail_settings(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    mail_outbox: object,
) -> None:
    from email import message_from_bytes, policy
    from pathlib import Path

    from app.access.models import AppUser, AuditEvent
    from app.outreach.enums import AppRole

    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in IDENTITY:
        say(client, coordinator_headers, conversation_id, line)
    _rewind(conversation_id, 10.5)
    stop = say(client, coordinator_headers, conversation_id, "yes")
    times = say(client, coordinator_headers, conversation_id, stop["choices"][0]["value"])
    say(client, coordinator_headers, conversation_id, times["choices"][0]["value"])

    [item] = db.scalars(select(WorklistItem)).all()
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action_type == "email.admin_alert"))
    assert event.resource_id == item.worklist_item_id
    assert " · not_sent · to " in event.change_description  # no SMTP: saved, not sent
    [saved] = list(Path(str(mail_outbox)).glob("*.eml"))
    email = message_from_bytes(saved.read_bytes(), policy=policy.default)
    mrn = running["patient"].patient_id  # type: ignore[attr-defined]
    admins = db.scalars(select(AppUser.email).where(AppUser.role == AppRole.ADMIN)).all()
    assert set(email["To"].split(", ")) == set(admins)  # every active Admin
    assert email["Subject"].startswith(f"Action needed: call {mrn} back on ")
    body = email.get_content()
    assert f"/worklist?item={item.worklist_item_id}" in body
    assert running["patient"].full_name not in body  # MRN only, no name  # type: ignore[attr-defined]


def test_an_ordinary_callback_sends_no_email(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    from app.access.models import AuditEvent

    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in ["Yes", "May 17th 1960"]:
        say(client, coordinator_headers, conversation_id, line)
    say(client, coordinator_headers, conversation_id, "Not now, call me Monday at 2 pm")
    sent = db.scalars(select(AuditEvent).where(AuditEvent.action_type == "email.admin_alert"))
    assert sent.all() == []  # the agent makes this call itself


def test_safety_still_comes_first_at_the_time_limit(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in IDENTITY:
        say(client, coordinator_headers, conversation_id, line)
    _rewind(conversation_id, 11)
    reply = say(client, coordinator_headers, conversation_id, "I have chest pain")
    assert "can't hold the line" not in reply["replies"][0]
    assert reply["waiting_for_person"] is True
