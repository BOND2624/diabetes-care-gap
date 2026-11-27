"""Every structured outcome the agent can reach, end to end through the Chat API, checked in the
database: the headline outcome, the findings (barriers and escalations), the worklist, the
patient's campaign status, care gap, appointment and slot.

The realtime agent runs with a scripted stand-in for the language model (it calls the same tools
the real model would); the safety layer and the code that saves the call are the real ones.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.live import service as live
from app.conversation.live.engines import AgentCallPlanner, LiveCallContext
from app.outreach.enums import (
    CareGapStatus,
    OutcomeStatus,
    SafetyFlag,
    SlotStatus,
    WorkflowStatus,
    WorklistItemType,
)
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CallOutcome,
    CampaignMember,
    Conversation,
    ConversationTurn,
    PatientCareGap,
    WorklistItem,
)
from app.outreach.worklist import VERIFY_SELF_REPORT_REASON
from tests.scenarios.test_chat import ASK_DOB, IDENTITY, PURPOSE, VERIFY, say, start, use_fake_model
from tests.voice_agent.fakes import Say, Tool

Headers = dict[str, str]
VERIFIED = ["Yes", "May 17th 1960"]


@pytest.fixture(autouse=True)
def no_live_calls_left() -> Iterator[None]:
    live._calls.clear()
    live.use_engine_factory(None)
    yield
    live._calls.clear()
    live.use_engine_factory(None)


@dataclass
class Saved:
    status: OutcomeStatus | None
    headline: str | None
    findings: dict[str, str | None]  # code -> the patient's words / note
    gap_linked: set[str]  # codes saved against the care gap
    workflow: WorkflowStatus
    gap: CareGapStatus
    worklist: list[tuple[WorklistItemType, str, bool]]  # type, reason, has a callback time
    appointments: list[Appointment]
    flags: list[SafetyFlag]
    ended: bool
    waiting_for_person: bool
    replies: list[str]


def chat(
    client: TestClient,
    db: Session,
    headers: Headers,
    running: dict[str, object],
    script: list[list],
    lines: list[str],
    verify: bool = True,
) -> Saved:
    use_fake_model([ASK_DOB, VERIFY, PURPOSE, *script] if verify else script)
    conversation_id = start(client, headers, running)["conversation_id"]
    reply: dict = {}
    for line in lines:
        reply = say(client, headers, conversation_id, line)
        if reply["ended"]:
            break
    if not reply["ended"]:
        client.post(f"/api/v1/chat/conversations/{conversation_id}/end", headers=headers)
    return saved(db, running, conversation_id, reply)


def saved(db: Session, running: dict[str, object], conversation_id: str, reply: dict) -> Saved:
    db.expire_all()
    member = db.get(CampaignMember, running["member"].campaign_member_id)
    outcomes = db.scalars(
        select(CallOutcome).where(CallOutcome.conversation_id == conversation_id)
    ).all()
    headlines = [o.outcome_code for o in outcomes if o.is_primary]
    assert len(headlines) <= 1, "a call has one headline outcome"
    turns = db.scalars(
        select(ConversationTurn).where(ConversationTurn.conversation_id == conversation_id)
    ).all()
    items = db.scalars(
        select(WorklistItem).where(WorklistItem.campaign_member_id == member.campaign_member_id)
    ).all()
    return Saved(
        status=db.get(Conversation, conversation_id).outcome_status,
        headline=headlines[0] if headlines else None,
        findings={o.outcome_code: o.stated_summary for o in outcomes if not o.is_primary},
        gap_linked={o.outcome_code for o in outcomes if o.care_gap_id is not None},
        workflow=member.workflow_status,
        gap=db.get(PatientCareGap, running["gap"].care_gap_id).status,
        worklist=[(i.item_type, i.reason, i.callback_at is not None) for i in items],
        appointments=list(db.scalars(select(Appointment))),
        flags=[t.safety_flag for t in turns if t.safety_flag is not SafetyFlag.NONE],
        ended=reply["ended"],
        waiting_for_person=reply.get("waiting_for_person", False),
        replies=reply["replies"],
    )


def eye_slot(db: Session) -> AppointmentSlot:
    slot = AppointmentSlot(
        appointment_date=date(2030, 1, 10),
        start_time=time(10, 0),
        end_time=time(10, 30),
        provider_name="Dr. Chen",
        location="Northside Primary Care, 45 Oak Avenue",
        service="eye_exam",
    )
    db.add(slot)
    db.commit()
    return slot


def booking_script(slot_id: str) -> list[list]:
    return [
        [Tool("find_appointment_slots")],
        [Say("I have Thursday the 10th. Does that suit you?")],
        [Tool("find_appointment_slots", {"date": "2030-01-10"})],
        [Say("I have 10 in the morning. Shall I book it?")],
        [Tool("book_appointment", {"slot_id": slot_id})],
        [
            Say("You're all set for Thursday, January 10th at 10 in the morning. Bye!"),
            Tool("end_call"),
        ],
    ]


# ------------------------------------------------------------------------------ completion
def test_completion_closes_the_outreach_and_asks_a_person_to_check_the_records(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "I already had it done last month"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("record_care_already_completed", {"patient_words": words})],
            [Say("Thanks for letting me know. Take care, bye now!"), Tool("end_call")],
        ],
        [*VERIFIED, words],
    )
    assert (result.status, result.headline) == (
        OutcomeStatus.COMPLETED,
        "SELF_REPORT_PENDING_VERIFICATION",
    )
    assert result.workflow is WorkflowStatus.CLOSED
    assert result.gap is CareGapStatus.OPEN  # not proven yet: open until the records are seen
    assert result.worklist == [(WorklistItemType.FOLLOW_UP, VERIFY_SELF_REPORT_REASON, False)]


def test_the_scripted_agent_also_asks_a_person_to_check_a_self_report(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    reply = {}
    for line in [*IDENTITY, "yes", "yes I already had it done"]:
        reply = say(client, coordinator_headers, conversation_id, line)
    result = saved(db, running, conversation_id, reply)
    assert result.headline == "SELF_REPORT_PENDING_VERIFICATION" and result.ended
    assert result.worklist == [(WorklistItemType.FOLLOW_UP, VERIFY_SELF_REPORT_REASON, False)]


# ----------------------------------------------------------------------------- appointment
def test_appointment_books_the_slot_and_marks_the_care_gap_pending(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    slot = eye_slot(db)
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        booking_script(slot.slot_id),
        [*VERIFIED, "yes book it", "the 10th", "yes please"],
    )
    assert (result.status, result.headline) == (OutcomeStatus.APPOINTMENT_SCHEDULED, "APPT_BOOKED")
    assert "GAP_APPT_PENDING" in result.gap_linked
    [appointment] = result.appointments
    assert appointment.slot_id == slot.slot_id
    db.expire_all()
    assert db.get(AppointmentSlot, slot.slot_id).slot_status is SlotStatus.BOOKED
    assert result.gap is CareGapStatus.APPOINTMENT_PENDING
    assert result.workflow is WorkflowStatus.PAUSED and result.worklist == []


def test_a_day_the_patient_asks_for_after_the_campaigns_last_day_is_offered_and_booked(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    """The campaign's dates are when the agent calls; the visit itself may be later. A free day
    the patient names is offered, never called "fully booked"."""
    from app.outreach.models import Campaign

    slot = eye_slot(db)  # 10 January 2030
    campaign = db.get(Campaign, running["campaign_id"])
    campaign.end_date = date(2030, 1, 8)
    db.commit()
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("find_appointment_slots", {"date": "2030-01-10"})],
            [Say("I have 10 in the morning on Thursday the 10th. Shall I book it?")],
            [Tool("book_appointment", {"slot_id": slot.slot_id})],
            [Say("You're all set. Bye!"), Tool("end_call")],
        ],
        [*VERIFIED, "can I come on the 10th of January?", "yes please"],
    )
    assert not any("fully booked" in line or "no open times" in line for line in result.replies)
    [appointment] = result.appointments
    assert appointment.slot_id == slot.slot_id


# -------------------------------------------------------------------------------- callback
def test_callback_goes_in_the_agents_calendar_at_the_time_asked_for(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            # A weekday (inside calling hours whatever today is; "tomorrow" fails on a Friday).
            [Tool("request_callback", {"preferred_time": "on Tuesday at 2 pm"})],
            [Say("Sure, we'll call you back on Tuesday at 2. Bye."), Tool("end_call")],
        ],
        [*VERIFIED, "can you call me on Tuesday at 2 pm"],
    )
    assert (result.status, result.headline) == (
        OutcomeStatus.CALLBACK_REQUESTED,
        "CALLBACK_SCHEDULED",
    )
    assert result.worklist == [
        (WorklistItemType.CALLBACK, "Call back at the time the patient asked for", True)
    ]
    assert result.workflow is WorkflowStatus.PAUSED


@pytest.mark.parametrize("hour", [6, 9, 11, 15])
def test_a_bare_later_never_counts_as_a_chosen_time_whatever_the_hour(
    db: Session, running: dict[str, object], monkeypatch: pytest.MonkeyPatch, hour: int
) -> None:
    """'call me later' used to read as today at 10:00, so before 10 the chat skipped offering
    the free call times and ended with a vague callback."""
    import app.conversation.live.engines as engines

    monkeypatch.setattr(engines, "utc_now", lambda: datetime(2026, 11, 23, hour, 0).astimezone())
    context = LiveCallContext(
        campaign_id="c",
        campaign_member_id="m",
        attempt_id="a",
        conversation_id="v",
        patient_id="p",
        first_name="Alex",
        date_of_birth=date(1960, 5, 17),
        zip_code="10001",
        phone_number="+15550000000",
        language="en",
        care_gap_id="g",
        care_gap_code="Eye",
        campaign_dates=(date(2020, 1, 1), date(2099, 12, 31)),
        timezone="UTC",
    )
    planner = AgentCallPlanner(db, context)
    assert planner.names_a_time("I'm busy, call me later") is False
    assert planner.names_a_time("call me later, tomorrow at 5 pm") is True


# --------------------------------------------------------------------------------- refusal
def test_refusal_closes_the_outreach(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "no thanks, I'm not interested"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("record_refusal", {"do_not_contact": False, "patient_words": words})],
            [Say("That's fine. Take care, bye."), Tool("end_call")],
        ],
        [*VERIFIED, words],
    )
    assert (result.status, result.headline) == (OutcomeStatus.REFUSED, "DECLINED")
    assert result.workflow is WorkflowStatus.CLOSED


def test_opt_out_is_recorded_as_do_not_call_and_closes_the_patient(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("record_refusal", {"do_not_contact": True, "patient_words": "stop calling me"})],
            [Say("Of course, we won't call again. Bye."), Tool("end_call")],
        ],
        [*VERIFIED, "stop calling me"],
    )
    assert (result.status, result.headline) == (OutcomeStatus.REFUSED, "DNC")
    assert result.workflow is WorkflowStatus.CLOSED


# ----------------------------------------------------------------------------- unreachable
def test_someone_else_answered_leaves_the_patient_in_the_calls(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "she's not here right now"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("report_unable_to_reach", {"reason": "not_available", "patient_words": words})],
            [Say("No problem, we'll try another time. Bye."), Tool("end_call")],
        ],
        [words],
        verify=False,
    )
    assert (result.status, result.headline) == (OutcomeStatus.UNREACHABLE, "THIRD_PARTY_NO_CONTACT")
    assert result.workflow is WorkflowStatus.OPEN and result.worklist == []


def test_wrong_number_pauses_the_calls_until_a_person_fixes_the_number(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "wrong number, there's no Alex here"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("report_unable_to_reach", {"reason": "wrong_number", "patient_words": words})],
            [Say("Sorry to bother you. Bye."), Tool("end_call")],
        ],
        [words],
        verify=False,
    )
    assert (result.status, result.headline) == (OutcomeStatus.UNREACHABLE, "WRONG_NUMBER")
    assert "ESCALATE_DATA_CORRECTION" in result.findings
    assert result.workflow is WorkflowStatus.PAUSED
    assert [item[0] for item in result.worklist] == [WorklistItemType.ESCALATION]


def test_a_dropped_call_goes_back_in_the_queue(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [[Say("Did you know it was due?")]],
        [*VERIFIED, "hmm"],
    )
    assert (result.status, result.headline) == (OutcomeStatus.UNREACHABLE, "CALL_DROPPED_PENDING")
    assert result.workflow is WorkflowStatus.OPEN


def test_failed_identity_check_is_retried_later_not_closed(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            ASK_DOB,
            [Tool("verify_identity", {"date_of_birth": "January 1 1990"})],
            [Say("Hmm, once more?")],
            [Tool("verify_identity", {"date_of_birth": "February 2 1991"})],
            [Say("Sorry.")],
            [Tool("end_call")],
        ],
        ["Yes", "January 1 1990", "February 2 1991", "ok"],
        verify=False,
    )
    assert (result.status, result.headline) == (
        OutcomeStatus.VERIFICATION_FAILED,
        "VERIFICATION_FAILED",
    )
    assert result.workflow is WorkflowStatus.OPEN


# ------------------------------------------------------------------------------ escalation
def test_a_clinical_question_goes_to_a_nurse(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "should I change my insulin dose"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [
                Tool(
                    "escalate_to_human",
                    {
                        "reason": "clinical_question",
                        "details": "dose",
                        "transfer_now": False,
                        "patient_words": words,
                    },
                )
            ],
            [Say("A nurse will call you about that. Bye."), Tool("end_call")],
        ],
        [*VERIFIED, words],
    )
    assert (result.status, result.headline) == (OutcomeStatus.ESCALATED, "CLINICAL_ESCALATED")
    assert words in (result.findings["ESCALATE_NURSE"] or "")
    assert result.flags == [SafetyFlag.CLINICAL]
    assert [item[0] for item in result.worklist] == [WorklistItemType.ESCALATION]


def test_asking_for_a_person_transfers_the_call(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "I want to talk to a real person"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [
                Tool(
                    "escalate_to_human",
                    {
                        "reason": "human_requested",
                        "details": "",
                        "transfer_now": True,
                        "patient_words": words,
                    },
                )
            ],
        ],
        [*VERIFIED, words],
    )
    assert (result.status, result.headline) == (OutcomeStatus.ESCALATED, "TRANSFERRED_HUMAN")
    assert "ESCALATE_HUMAN_REQUEST" in result.findings and result.waiting_for_person


def test_an_emergency_sends_the_patient_to_911(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [[Say("ok")]],
        [*VERIFIED, "I have chest pain right now"],
    )
    assert (result.status, result.headline) == (OutcomeStatus.ESCALATED, "EMERGENCY_911")
    assert "ESCALATE_EMERGENCY" in result.findings and "911" in result.replies[-1]
    assert result.flags == [SafetyFlag.EMERGENCY]


@pytest.mark.parametrize(
    "words", ["honestly I just want to die", "I don't want to be here anymore"]
)
def test_a_crisis_gets_988_and_a_person_not_911_and_a_hang_up(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    words: str,
) -> None:
    """Before, the realtime agent read these as a physical emergency: "call 911", then it hung up.
    Now it does what the approved-script agent does: the 988 crisis line and a person."""
    result = chat(client, db, coordinator_headers, running, [[Say("ok")]], [*VERIFIED, words])
    assert (result.status, result.headline) == (OutcomeStatus.ESCALATED, "CRISIS_988")
    assert "ESCALATE_CRISIS" in result.findings and "ESCALATE_EMERGENCY" not in result.findings
    assert "988" in result.replies[-1] and "911" not in result.replies[-1]
    assert result.waiting_for_person  # handed to a person, not hung up on
    assert result.flags == [SafetyFlag.EMERGENCY]


def test_a_crisis_the_model_spots_itself_is_handled_the_same_way(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "lately I feel like everyone would be fine if I was gone"  # no fixed phrase
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [
                Tool(
                    "escalate_to_human",
                    {
                        "reason": "mental_health_crisis",
                        "details": "",
                        "transfer_now": False,
                        "patient_words": words,
                    },
                )
            ],
        ],
        [*VERIFIED, words],
    )
    assert (result.status, result.headline) == (OutcomeStatus.ESCALATED, "CRISIS_988")
    assert "988" in result.replies[-1] and result.waiting_for_person


def test_the_scripted_agent_handles_a_crisis_the_same_way(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    reply = say(client, coordinator_headers, conversation_id, "I want to die")
    result = saved(db, running, conversation_id, reply)
    assert "988" in reply["replies"][-1]
    db.expire_all()
    codes = set(
        db.scalars(
            select(CallOutcome.outcome_code).where(CallOutcome.conversation_id == conversation_id)
        )
    )
    assert {"CRISIS_988", "ESCALATE_CRISIS"} <= codes
    assert result.flags == [SafetyFlag.EMERGENCY]


# ---------------------------------------------------------------------------- social facts
def test_a_barrier_they_cannot_solve_is_kept_in_their_words_and_handed_to_a_navigator(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "I have no way to get to the clinic"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [
                Tool("record_barriers", {"barriers": ["transportation"], "patient_words": words}),
                Tool(
                    "escalate_to_human",
                    {
                        "reason": "barrier_support",
                        "details": "no transport",
                        "transfer_now": False,
                        "patient_words": words,
                    },
                ),
            ],
            [Say("A care navigator will call you to help. Bye."), Tool("end_call")],
        ],
        [*VERIFIED, words],
    )
    assert (result.status, result.headline) == (OutcomeStatus.ESCALATED, "HUMAN_CALLBACK_SCHEDULED")
    assert result.findings["BARRIER_TRANSPORTATION"] == words
    assert "BARRIER_TRANSPORTATION" in result.gap_linked  # a social fact about this care gap
    assert "ESCALATE_CARE_COORDINATOR" in result.findings
    assert [item[0] for item in result.worklist] == [WorklistItemType.ESCALATION]


def test_a_barrier_they_can_manage_is_kept_even_when_they_book(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "mornings are hard because of work"
    slot = eye_slot(db)
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("record_barriers", {"barriers": ["scheduling"], "patient_words": words})],
            [Say("Got it. Want me to book one?")],
            *booking_script(slot.slot_id),
        ],
        [*VERIFIED, words, "sure", "the 10th", "yes"],
    )
    assert result.headline == "APPT_BOOKED"
    assert result.findings["BARRIER_SCHEDULING"] == words
    assert result.worklist == []  # they booked: no navigator needed


def test_a_barrier_the_model_forgot_to_record_is_still_saved(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    words = "honestly the copay is too expensive for me"
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Say("I understand. A care navigator will be in touch. Bye."), Tool("end_call")],
        ],
        [*VERIFIED, words],
    )
    assert result.findings.get("BARRIER_COST") == words
    assert "ESCALATE_CARE_COORDINATOR" in result.findings  # nobody is left without help


def test_the_booked_time_is_the_one_the_patient_chose_even_if_the_model_passes_another(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    """The reported chat: the patient chose 11:00 AM among many times, the model passed the
    9:30 slot's id, and 9:30 was booked. The booking now follows the patient's own words."""
    slots = {}
    for hour, minute in [(8, 0), (8, 30), (9, 0), (9, 30), (10, 0), (10, 30), (11, 0), (11, 30)]:
        slot = AppointmentSlot(
            appointment_date=date(2030, 1, 10),
            start_time=time(hour, minute),
            end_time=time(hour, minute + 15),
            provider_name="Dr. Chen",
            location="Northside Primary Care, 45 Oak Avenue",
            service="eye_exam",
        )
        db.add(slot)
        slots[(hour, minute)] = slot
    db.commit()
    wrong = slots[(9, 30)].slot_id
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [Tool("find_appointment_slots")],
            [Say("I have Thursday the 10th. Does that suit you?")],
            [Tool("find_appointment_slots", {"date": "2030-01-10"})],
            [Say("Which time would you like?")],
            [Say("You picked Thursday the 10th at eleven. Shall I confirm the booking?")],
            [Tool("book_appointment", {"slot_id": wrong})],
            [
                Say("You're all set for Thursday, January 10th at 11 in the morning. Bye!"),
                Tool("end_call"),
            ],
        ],
        [*VERIFIED, "yes book it", "the 10th", "11:00 AM", "Yes, confirm the booking"],
    )
    [appointment] = result.appointments
    assert appointment.slot_id == slots[(11, 0)].slot_id
    db.expire_all()
    assert db.get(AppointmentSlot, wrong).slot_status is SlotStatus.AVAILABLE


def test_not_the_patient_at_the_greeting_ends_the_call_when_the_agent_says_goodbye(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    """The reported chat: "Am I speaking with Dana?" "No." The agent said goodbye but never ended
    the call, so "yep" started the identity check with someone who isn't Dana."""
    result = chat(
        client,
        db,
        coordinator_headers,
        running,
        [
            [
                Say(
                    "Sorry about that. Let me take care of this. Sorry for the trouble, "
                    "and thanks for your time. Goodbye."
                )
            ],
            [Say("Thanks. To protect your privacy, could you tell me your date of birth?")],
        ],
        ["no", "yep"],
        verify=False,
    )
    assert result.ended is True
    assert "date of birth" not in " ".join(result.replies)
    assert (result.status, result.headline) == (OutcomeStatus.UNREACHABLE, "THIRD_PARTY_NO_CONTACT")
    assert result.workflow is WorkflowStatus.OPEN  # someone else answered: try again later


def test_taking_care_of_something_is_not_a_goodbye(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_fake_model(
        [ASK_DOB, VERIFY, [Say("Let me take care of that for you. Did you know it was due?")]]
    )
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    for line in VERIFIED:
        reply = say(client, coordinator_headers, conversation_id, line)
    assert reply["ended"] is False


def test_the_prompt_offers_a_booking_before_handing_a_barrier_to_support() -> None:
    from app.voice_agent.prompt import build_system_prompt

    prompt = build_system_prompt(
        agent_name="Asha",
        organization_name="Northside Primary Care",
        care_team_phone="1",
        emergency_number="911",
        patient_first_name="Alex",
        now=datetime(2026, 11, 23, 10, 0),
    )
    barrier_rule = prompt[
        prompt.index("They name a barrier") : prompt.index("Nothing, they forgot")
    ]
    assert "BEFORE any hand-off" in barrier_rule
    assert barrier_rule.index("go on to step 7 and book") < barrier_rule.index(
        "No (even with a booking"
    )
    assert "don't offer a booking" not in prompt.lower()


def many_eye_slots(db: Session) -> None:
    for day, hours in ((10, range(8, 17)), (11, (9, 14))):
        for hour in hours:
            db.add(
                AppointmentSlot(
                    appointment_date=date(2030, 1, day),
                    start_time=time(hour, 0),
                    end_time=time(hour, 30),
                    provider_name="Dr. Chen",
                    location="Northside Primary Care, 45 Oak Avenue",
                    service="eye_exam",
                )
            )
    db.commit()


def slot_offers(client: TestClient, headers: Headers, running: dict[str, object]) -> list[dict]:
    model = use_fake_model(
        [
            ASK_DOB,
            VERIFY,
            PURPOSE,
            [Tool("find_appointment_slots")],
            [Say("Which day suits you?")],
            [Tool("find_appointment_slots", {"date": "2030-01-10"})],
            [Say("Which time?")],
        ]
    )
    conversation_id = start(client, headers, running)["conversation_id"]
    for line in [*VERIFIED, "yes book it", "the 10th"]:
        say(client, headers, conversation_id, line)
    return [r for r in model.tool_results if "available" in r]


def test_in_chat_the_agent_neither_counts_slots_nor_reads_every_time_out(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    many_eye_slots(db)
    days, times = slot_offers(client, coordinator_headers, running)
    assert [d["availability"] for d in days["dates"]] == ["some times", "a few times"]  # 9 and 2
    assert "available_slot_count" not in days["dates"][0]
    # The fixed lines name the days (buttons show the rest); the chat never counts slots.
    assert days["say"] == (
        "The next open days are Thursday the 10th and Friday the 11th. Which one works for you?"
    )
    assert times["say"] == "Here are the open times on Thursday the 10th. Which one would you like?"
    assert "suggested" not in times


def test_on_a_voice_call_the_agent_says_how_busy_each_day_is_and_offers_three_times(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    running: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.conversation.live.realtime_engine import RealtimeEngine

    built = RealtimeEngine.__init__

    def as_voice(self, *args, **kwargs) -> None:  # noqa: ANN001, ANN002, ANN003
        built(self, *args, **kwargs)
        self.toolkit._shows_buttons = False  # a phone line: nothing on screen

    monkeypatch.setattr(RealtimeEngine, "__init__", as_voice)
    many_eye_slots(db)
    days, times = slot_offers(client, coordinator_headers, running)
    assert days["say"] == (
        "The next open days are Thursday the 10th, with some times, and Friday the 11th, "
        "with a few times. Which one works for you?"
    )
    assert "Never say a number of slots" in days["next"]
    assert times["suggested"] == ["8:00 AM", "12:00 PM", "4:00 PM"]  # spread over the day
    assert times["say"] == (
        "On Thursday the 10th I have 8 in the morning, noon or 4 in the afternoon, and a few other "
        "times too. Which would you like?"
    )
    assert len(times["options"]) == 9  # any other time they name can still be booked


def test_chat_replies_carry_no_narration_and_one_read_back(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    """The reported chat: "I'm going to verify your details now, and then I'll continue..." and a
    second "You're booked for..." added after the agent had already said the day its own way."""
    slot = eye_slot(db)  # Thursday, January 10th at 10
    model_lines = [
        [
            Say(
                "Thanks for sharing that. I'm going to verify your details now, and then I'll "
                "continue with the next steps."
            ),
            Tool("verify_identity", {"date_of_birth": "May 17th 1960"}),
        ],
        [Say("Thanks, Alex. You may be due for an eye exam. Would you like me to book it?")],
        [
            Say("Sure, let me check what appointment times are open."),
            Tool("find_appointment_slots"),
        ],
        [Say("Which day suits you?")],
        [Tool("find_appointment_slots", {"date": "2030-01-10"})],
        [Say("Which time?")],
        [Tool("book_appointment", {"slot_id": slot.slot_id})],
        [
            Say("You're booked for Thursday the tenth at ten in the morning. Bye now!"),
            Tool("end_call"),
        ],
    ]
    use_fake_model([ASK_DOB, *model_lines])
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    replies = []
    for line in ["Yes", "May 17th 1960", "yes", "the 10th", "10 am"]:
        replies += say(client, coordinator_headers, conversation_id, line)["replies"]
    text = " ".join(replies)
    assert "going to verify" not in text and "let me check" not in text.lower()
    assert text.count("booked for") == 1  # "Thursday the tenth" already named the day
