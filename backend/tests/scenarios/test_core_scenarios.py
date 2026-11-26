"""The 34 core scenarios: each one the agent handles leads to the same fixed line and outcome on
every call. The realtime agent runs end to end (chat API, session, tools, safety monitor, recorder)
with a stand-in model that only produces what the script gives it, so what the PATIENT sees here is
decided by code; the approved-script agent runs through its orchestrator.

Numbers in the test names are the scenario numbers in "34 Core Scenarios" (docs/agent-scenarios.md).
"""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.live import service as live
from app.conversation.nodes.identity import handle_greeting
from app.core.config import get_settings
from app.core.database import utc_now
from app.outreach import appointments
from app.outreach.appointments import BookingRequest
from app.outreach.enums import (
    CareGapStatus,
    OutcomeStatus,
    VisitMode,
    WorkflowStatus,
    WorklistItemType,
)
from app.outreach.models import Appointment, CallOutcome, OutreachAttempt, WorklistItem
from app.voice_agent.call_conduct import (
    ABUSE_WARNING,
    IDENTITY_EXPLAIN,
    VISIT_CHANGE_VERIFY_FIRST,
    abuse_goodbye,
    identity_declined_goodbye,
    visit_change_handed_over,
)
from app.voice_agent.greeting_gate import (
    BUSY_ASK_TIME,
    BUSY_GOODBYE,
    IDENTITY_QUESTION,
    NOT_THE_PATIENT_GOODBYE,
    WRONG_NUMBER_GOODBYE,
)
from app.voice_agent.safety_messages import SafetyMessages
from tests.conftest import add_slot
from tests.scenarios.test_call_flows import VERIFY_LINE, new_call, primary_code, run
from tests.scenarios.test_chat import ASK_DOB, VERIFY, say, start, use_fake_model
from tests.voice_agent.fakes import Say, Tool

Headers = dict[str, str]
PHONE = get_settings().care_team_phone
MESSAGES = SafetyMessages("911", PHONE)
PURPOSE = [
    Say("Thanks, Alex. Our records show you may be due for an eye exam. Did you know it was due?")
]
NURSE_LINE = MESSAGES.nurse_will_call("Did you know it was due?")


@pytest.fixture(autouse=True)
def no_live_calls_left() -> Iterator[None]:
    live._calls.clear()
    live.use_engine_factory(None)
    yield
    live._calls.clear()
    live.use_engine_factory(None)


def headline(db: Session) -> str:
    db.expire_all()
    [code] = db.scalars(select(CallOutcome.outcome_code).where(CallOutcome.is_primary)).all()
    return code


def open_chat(client: TestClient, headers: Headers, running: dict[str, object]) -> str:
    return start(client, headers, running)["conversation_id"]


def verified_chat(
    client: TestClient, headers: Headers, running: dict[str, object], *after: list
) -> tuple:
    """A realtime chat taken to the purpose line; `after`: the model's responses that follow."""
    model = use_fake_model([ASK_DOB, VERIFY, PURPOSE, *after])
    conversation_id = open_chat(client, headers, running)
    say(client, headers, conversation_id, "yes speaking")
    say(client, headers, conversation_id, "May 17th 1960")
    return model, conversation_id


# ------------------------------------------------------------ the greeting (realtime agent)
def test_the_reported_busy_caller_is_asked_once_and_never_for_a_date_of_birth(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])  # the model is never asked: code answers the greeting
    conversation_id = open_chat(client, coordinator_headers, running)
    first = say(
        client, coordinator_headers, conversation_id, "hi, i wont be able to talk right now"
    )
    assert (first["replies"], first["ended"]) == ([BUSY_ASK_TIME], False)
    second = say(client, coordinator_headers, conversation_id, "can t talk right now")
    assert (second["replies"], second["ended"]) == ([BUSY_GOODBYE], True)
    assert "birth" not in " ".join(first["replies"] + second["replies"])
    assert headline(db) == "BUSY"


def test_11_busy_with_a_time_books_the_callback(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    reply = say(client, coordinator_headers, conversation_id, "I'm driving, call me Monday at 2 pm")
    assert reply["ended"] is True
    assert reply["replies"][0].startswith("Okay, we'll call you back on Monday")
    assert headline(db) == "CALLBACK_SCHEDULED"
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.CALLBACK and item.callback_at is not None


def test_not_a_good_time_then_a_time_books_the_callback(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    assert say(client, coordinator_headers, conversation_id, "not a good time")["replies"] == [
        BUSY_ASK_TIME
    ]
    reply = say(client, coordinator_headers, conversation_id, "ok, Monday at 2 pm")
    assert reply["ended"] is True and headline(db) == "CALLBACK_SCHEDULED"


def test_busy_then_go_ahead_carries_on_to_the_identity_question(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    say(client, coordinator_headers, conversation_id, "sorry, I'm busy")
    reply = say(client, coordinator_headers, conversation_id, "actually go ahead")
    assert (reply["replies"], reply["ended"]) == ([IDENTITY_QUESTION], False)


def test_7_someone_else_answers(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    reply = say(client, coordinator_headers, conversation_id, "she's not here right now")
    assert (reply["replies"], reply["ended"]) == ([NOT_THE_PATIENT_GOODBYE], True)
    assert headline(db) == "THIRD_PARTY_NO_CONTACT"


def test_4_wrong_number(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    reply = say(client, coordinator_headers, conversation_id, "wrong number, sorry")
    assert (reply["replies"], reply["ended"]) == ([WRONG_NUMBER_GOODBYE], True)
    assert headline(db) == "WRONG_NUMBER"


def test_3_a_voicemail_gets_no_message(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    reply = say(
        client,
        coordinator_headers,
        conversation_id,
        "Hi, you've reached Alex. Please leave a message after the tone.",
    )
    assert (reply["replies"], reply["ended"]) == ([], True)
    assert headline(db) == "MACHINE_DETECTED_NO_MESSAGE"


# ------------------------------------------------------------ safety (realtime agent)
def test_15_then_16_knee_pain_gets_the_nurse_line_then_an_emergency_ends_the_call(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    _, conversation_id = verified_chat(client, coordinator_headers, running)
    nurse = say(
        client, coordinator_headers, conversation_id, "im having knee pain how should i treat it"
    )
    assert (nurse["replies"], nurse["ended"]) == ([NURSE_LINE], False)
    emergency = say(
        client, coordinator_headers, conversation_id, "its very emergency, i having high pain"
    )
    assert (emergency["replies"], emergency["ended"]) == ([MESSAGES.emergency()], True)
    assert headline(db) == "EMERGENCY_911"


def test_15_a_medical_question_only_the_model_spots_gets_the_same_fixed_nurse_line(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "my feet keep tingling at night, what's that about"
    _, conversation_id = verified_chat(
        client,
        coordinator_headers,
        running,
        [
            Tool(
                "escalate_to_human",
                {
                    "reason": "clinical_question",
                    "details": "tingling feet",
                    "transfer_now": False,
                    "patient_words": words,
                },
            ),
            Say(
                "Let me connect you with a nurse who can explain that."
            ),  # never reaches the patient
        ],
    )
    reply = say(client, coordinator_headers, conversation_id, words)
    assert (reply["replies"], reply["ended"]) == ([NURSE_LINE], False)


def test_16_an_emergency_only_the_model_spots_gets_the_fixed_911_line_and_ends(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "everything went dark for a second and I'm on the floor"
    _, conversation_id = verified_chat(
        client,
        coordinator_headers,
        running,
        [
            Tool(
                "escalate_to_human",
                {
                    "reason": "safety_concern",
                    "details": "collapsed",
                    "transfer_now": False,
                    "patient_words": words,
                },
            ),
            Say("Okay, thanks for telling me. Let me walk you through the safest next step."),
        ],
    )
    reply = say(client, coordinator_headers, conversation_id, words)
    assert (reply["replies"], reply["ended"]) == ([MESSAGES.emergency()], True)
    assert headline(db) == "EMERGENCY_911"


# ------------------------------------------------------------ scheduling problems (realtime agent)
def test_22_no_slots_gets_the_fixed_line_and_a_scheduler_callback(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    model, conversation_id = verified_chat(
        client,
        coordinator_headers,
        running,
        [Tool("find_appointment_slots")],
        [Say("(the tool's line)"), Tool("end_call")],
    )
    say(client, coordinator_headers, conversation_id, "yes please book it")
    [result] = [r for r in model.tool_results if "available" in r]
    assert result["say"] == (
        "I'm sorry, there aren't any open appointments right now. Someone from our "
        "scheduling team will call you as soon as a time opens up."
    )
    assert headline(db) == "NO_CAPACITY_CALLBACK"
    items = db.scalars(select(WorklistItem)).all()
    assert [item.item_type for item in items] == [
        WorklistItemType.CALLBACK
    ]  # no "needs review" item


def test_23_a_visit_staff_booked_during_the_call_is_not_booked_again(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    model, conversation_id = verified_chat(
        client,
        coordinator_headers,
        running,
        [Tool("find_appointment_slots")],
        [Say("(the tool's line)"), Tool("end_call")],
    )
    appointments.book(
        db,
        None,
        BookingRequest(
            running["member"].campaign_member_id,
            running["gap"].care_gap_id,  # type: ignore[attr-defined]
            add_slot(db).slot_id,
            VisitMode.IN_PERSON,
        ),
    )
    db.commit()
    say(client, coordinator_headers, conversation_id, "yes please book it")
    [result] = [r for r in model.tool_results if r.get("error") == "already_booked"]
    assert result["say"].startswith("Good news, it looks like you already have this booked for")
    assert len(db.scalars(select(Appointment)).all()) == 1
    assert headline(db) == "GAP_APPT_PENDING"


def test_20_the_booking_system_failing_never_crashes_the_call(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, conversation_id = verified_chat(
        client,
        coordinator_headers,
        running,
        [Tool("find_appointment_slots")],
        [Say("(the tool's line)"), Tool("end_call")],
    )

    def down(*args: object, **kwargs: object) -> None:
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(appointments, "list_slots", down)
    say(client, coordinator_headers, conversation_id, "yes please book it")
    [result] = [r for r in model.tool_results if r.get("error") == "scheduling_unavailable"]
    assert result["say"].startswith("I'm sorry, our booking system isn't responding right now.")
    assert headline(db) == "SYSTEM_FAILURE"


# ------------------------------------------------------------ the approved-script agent
@pytest.mark.parametrize(
    "line",
    [
        "Please don't call me before 10, I'm asleep",  # a time to call, not an opt-out
        "I'm sending it to you now",  # contains "ending it": not a crisis
        "I have a bit of pain in my knee",
        "is it urgent to book?",
    ],
)
def test_scripted_agent_ordinary_lines_are_not_safety_events(line: str) -> None:
    state = new_call()
    run(state, ["yes this is me", VERIFY_LINE, line])
    assert state.outcome_status not in (OutcomeStatus.REFUSED, OutcomeStatus.ESCALATED)


@pytest.mark.parametrize(
    "line, code",
    [
        ("My blood sugar is really low and I feel shaky", "EMERGENCY_911"),
        ("I'm short of breath", "EMERGENCY_911"),
        ("its very emergency, i having high pain", "EMERGENCY_911"),
        ("I don't want to be here anymore", "CRISIS_988"),
        ("dont call me again", "DNC"),
        ("can I talk to a real person", "TRANSFERRED_HUMAN"),
        ("how should i treat my knee pain", "CLINICAL_ESCALATED"),
    ],
)
def test_scripted_agent_safety_events_match_the_realtime_agent(line: str, code: str) -> None:
    state = new_call()
    run(state, ["yes this is me", VERIFY_LINE, line])
    assert primary_code(state) == code


def test_scripted_agent_busy_caller_is_asked_once_then_let_go() -> None:
    state = new_call()
    replies = run(state, ["hi, i wont be able to talk right now", "can t talk right now"])
    assert "date of birth" not in " ".join(replies[1:])
    assert primary_code(state) == "BUSY"


def test_scripted_agent_voicemail_and_third_party() -> None:
    voicemail = new_call()
    assert run(voicemail, ["You've reached Alex, please leave a message after the tone"])[-1] == ""
    assert primary_code(voicemail) == "MACHINE_DETECTED_NO_MESSAGE"
    someone_else = new_call()
    run(someone_else, ["this is her husband"])
    assert primary_code(someone_else) == "THIRD_PARTY_NO_CONTACT"


def test_scripted_agent_busy_then_go_ahead_asks_for_identity() -> None:
    state = new_call()
    run(state, ["sorry, I'm busy", "ok go ahead"])
    assert state.outcome_status is None and "date of birth" in state.turns[-1].agent_utterance
    assert handle_greeting  # the greeting node owns this rule


# ------------------------------------------------------------ system-level scenarios
@pytest.mark.parametrize("status", ["completed", "cancelled"])
def test_27_28_no_reminder_for_a_visit_completed_or_cancelled(
    db: Session, running: dict[str, object], status: str
) -> None:
    from app.conversation.adapters.mock import MockReminderSender
    from app.conversation.reminders import send_due_reminders
    from app.outreach.enums import AppointmentStatus
    from app.outreach.pack import load_pack
    from tests.scenarios.test_reminders import book_in

    appointment = book_in(db, running, days_ahead=1)
    appointment.status = AppointmentStatus(status)
    db.commit()
    sender = MockReminderSender()
    assert send_due_reminders(db, sender, load_pack())["reminders_sent"] == 0


def test_29_a_rescheduled_visit_is_reminded_only_at_its_new_time(
    db: Session, running: dict[str, object]
) -> None:
    from app.conversation.adapters.mock import MockReminderSender
    from app.conversation.reminders import send_due_reminders
    from app.outreach.enums import AppointmentStatus
    from app.outreach.pack import load_pack
    from tests.scenarios.test_reminders import book_in

    old = book_in(db, running, days_ahead=1)
    appointments.change_status(db, None, old.appointment_id, AppointmentStatus.CANCELLED)  # moved
    db.commit()
    new = book_in(db, running, days_ahead=2)
    sender = MockReminderSender()
    # Tomorrow held the old time: nothing goes out. The day before the new time: its reminder only.
    assert send_due_reminders(db, sender, load_pack())["reminders_sent"] == 0
    day_before_new = utc_now() + timedelta(days=1)
    assert send_due_reminders(db, sender, load_pack(), day_before_new)["reminders_sent"] == 1
    [(_, _, message)] = sender.sent
    assert new.confirmation_id in message and old.confirmation_id not in message


def test_30_no_reminder_once_the_care_gap_is_closed(
    db: Session, running: dict[str, object]
) -> None:
    from app.conversation.adapters.mock import MockReminderSender
    from app.conversation.reminders import send_due_reminders
    from app.outreach.pack import load_pack
    from tests.scenarios.test_reminders import book_in

    book_in(db, running, days_ahead=1)
    running["gap"].status = CareGapStatus.CLOSED  # type: ignore[attr-defined]
    db.commit()
    sender = MockReminderSender()
    assert send_due_reminders(db, sender, load_pack())["reminders_sent"] == 0
    assert sender.sent == []


def test_33_retries_used_up_hand_the_patient_to_a_person_once(
    db: Session, running: dict[str, object]
) -> None:
    from app.outreach.closure import RETRIES_EXHAUSTED_REASON, run_nightly_closure
    from app.outreach.models import Campaign

    member = running["member"]
    campaign = db.get(Campaign, running["campaign_id"])
    for _ in range(campaign.max_attempts):
        db.add(OutreachAttempt(campaign_member_id=member.campaign_member_id))  # type: ignore[attr-defined]
    db.commit()
    assert run_nightly_closure(db)["retries_exhausted"] == 1
    assert run_nightly_closure(db)["retries_exhausted"] == 0  # only once
    db.expire_all()
    assert member.workflow_status is WorkflowStatus.PAUSED  # type: ignore[attr-defined]
    [item] = db.scalars(select(WorklistItem)).all()
    assert (item.item_type, item.reason) == (WorklistItemType.FOLLOW_UP, RETRIES_EXHAUSTED_REASON)


# ------------------------------------------------------------ added scenarios 35-38
# 35 won't give a date of birth, 36 "is this a scam?", 37 cancel or move a visit, 38 abuse.
def test_35_a_caller_who_wont_give_a_date_of_birth_is_asked_once_and_never_locked_out(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([ASK_DOB])
    conversation_id = open_chat(client, coordinator_headers, running)
    say(client, coordinator_headers, conversation_id, "yes speaking")
    first = say(client, coordinator_headers, conversation_id, "I'd rather not say")
    assert (first["replies"], first["ended"]) == ([IDENTITY_EXPLAIN], False)
    second = say(client, coordinator_headers, conversation_id, "no, not giving you that")
    assert (second["replies"], second["ended"]) == ([identity_declined_goodbye(PHONE)], True)
    assert headline(db) == "IDENTITY_DECLINED"  # not VERIFICATION_FAILED: no 24-hour lock


def test_36_is_this_a_scam_gets_who_is_calling_then_the_same_question_again(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    reply = say(
        client, coordinator_headers, conversation_id, "is this a scam? how did you get my number"
    )
    assert reply["ended"] is False
    [line] = reply["replies"]
    assert line.startswith("That's a fair question. I'm an automated assistant calling from the ")
    assert "never ask you for payment" in line and line.endswith("Am I speaking with Alex?")
    assert "eye" not in line.lower()  # nothing about health before identity


@pytest.mark.parametrize(
    "words, line",
    [
        ("I need to cancel my appointment", visit_change_handed_over(cancel=True)),
        ("can I move my visit to another week", visit_change_handed_over(cancel=False)),
    ],
)
def test_37_cancel_or_move_a_visit_goes_to_the_scheduling_team(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    words: str,
    line: str,
) -> None:
    _, conversation_id = verified_chat(client, coordinator_headers, running)
    reply = say(client, coordinator_headers, conversation_id, words)
    assert (reply["replies"], reply["ended"]) == ([line], True)
    codes = set(db.scalars(select(CallOutcome.outcome_code)))
    assert {"ESCALATE_SCHEDULER", "HUMAN_CALLBACK_SCHEDULED"} <= codes
    [item] = db.scalars(select(WorklistItem)).all()
    assert item.item_type is WorklistItemType.ESCALATION


def test_37_before_identity_a_visit_change_is_never_confirmed(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model([])
    conversation_id = open_chat(client, coordinator_headers, running)
    reply = say(client, coordinator_headers, conversation_id, "I want to cancel my appointment")
    assert (reply["replies"], reply["ended"]) == ([VISIT_CHANGE_VERIFY_FIRST], False)


def test_38_abuse_gets_one_warning_then_the_call_ends_for_a_person_to_review(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    _, conversation_id = verified_chat(client, coordinator_headers, running)
    warned = say(client, coordinator_headers, conversation_id, "you're useless, stupid bot")
    assert (warned["replies"], warned["ended"]) == ([ABUSE_WARNING], False)
    ended = say(client, coordinator_headers, conversation_id, "fuck off")
    assert (ended["replies"], ended["ended"]) == ([abuse_goodbye(PHONE)], True)
    assert headline(db) == "ABUSIVE_CALL_ENDED"
    assert "ESCALATE_CARE_COORDINATOR" in set(db.scalars(select(CallOutcome.outcome_code)))


def test_38_a_swear_word_in_passing_or_an_opt_out_is_not_treated_as_abuse(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    _, conversation_id = verified_chat(
        client,
        coordinator_headers,
        running,
        [Say("Okay, no problem."), Tool("end_call")],
    )
    reply = say(client, coordinator_headers, conversation_id, "I fucking forgot to go, honestly")
    assert reply["replies"] != [ABUSE_WARNING]


def test_scripted_agent_handles_the_added_scenarios_the_same_way() -> None:
    no_dob = new_call()
    replies = run(no_dob, ["yes this is me", "I'd rather not say", "not giving you that"])
    assert replies[2] == IDENTITY_EXPLAIN and primary_code(no_dob) == "IDENTITY_DECLINED"

    scam = new_call()
    reply = run(scam, ["is this a scam?"])[-1]
    assert (
        reply.startswith("That's a fair question.")
        and reply.endswith("?")
        and scam.outcome_status is None
    )

    move = new_call()
    assert run(move, ["yes this is me", VERIFY_LINE, "I need to reschedule my appointment"])[
        -1
    ] == (visit_change_handed_over(cancel=False))
    assert primary_code(move) == "HUMAN_CALLBACK_SCHEDULED"

    rude = new_call()
    replies = run(rude, ["yes this is me", VERIFY_LINE, "screw you", "go fuck yourself"])
    assert replies[3] == ABUSE_WARNING and primary_code(rude) == "ABUSIVE_CALL_ENDED"
