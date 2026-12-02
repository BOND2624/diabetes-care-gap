"""Browser calls: the realtime agent calls a campaign patient through the page's microphone, end
to end, offline, and the call is saved like a chat.

A stand-in realtime model "hears" the microphone: each audio chunk the page sends carries the
words it stands for, and the model answers with the transcript Azure's speech recognition would
send, then its scripted reply (and a little voice audio). So the whole path runs: page -> WebSocket
-> browser line -> agent session (safety, greeting and conduct gates, tools) -> page, and the
records: conversation, turns, outcomes, appointment, Worklist.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Iterator
from datetime import date
from datetime import time as time_of_day

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conversation.live import browser_call
from app.conversation.live import service as live
from app.core.security import create_token
from app.outreach.enums import AppRole, OutcomeStatus, WorkflowStatus, WorklistItemType
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CallOutcome,
    Conversation,
    ConversationTurn,
    WorklistItem,
)
from app.telephony.browser import BrowserMediaChannel
from app.telephony.contract import CallClosed, PatientAudio
from app.voice_agent.config import agent_settings
from app.voice_agent.greeting_gate import IDENTITY_QUESTION
from app.voice_agent.realtime import session as realtime_session
from app.voice_agent.safety_messages import SafetyMessages
from app.voice_agent.tools import (
    BARRIER_QUESTION,
    BOOK_QUESTION,
    CALLBACK_QUESTION,
    REASON_QUESTION,
)
from tests.conftest import API, add_user
from tests.scenarios.test_agent_outcomes import eye_slot
from tests.voice_agent.fakes import FakeRealtimeModel, Say, Tool

SOCKET = "/api/v1/browser-call/ws"
VOICE = base64.b64encode(b"\x00\x01" * 8).decode()  # a little agent audio
# In a script: the code answers this turn itself (a yes/no at one of its questions), so the model's
# own reply never comes.
SILENT = None
Headers = dict[str, str]


def spoken(words: str) -> dict:
    """A microphone chunk that, for the stand-in model, carries these words."""
    return {"type": "audio", "audio": base64.b64encode(words.encode()).decode()}


class ListeningModel(FakeRealtimeModel):
    """The stand-in model with ears: audio in -> the transcript, then its next scripted reply."""

    async def send(self, event: dict) -> None:
        if event["type"] == "input_audio_buffer.append":
            words = base64.b64decode(event["audio"]).decode()
            self.sent.append(event)
            self._events.put_nowait({"type": "input_audio_buffer.speech_started"})
            self._events.put_nowait({"type": "input_audio_buffer.speech_stopped"})
            self._events.put_nowait(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "transcript": words,
                }
            )
            if self._responses:  # server-side turn detection answers by itself
                if self._responses[0] is SILENT:
                    self._responses.pop(0)
                else:
                    self._emit_next_response(scripted=True)
            return
        await super().send(event)

    def _emit(self, outputs: list) -> None:
        # Spoken replies also come with voice audio, as on a real call.
        super()._emit(outputs)
        if any(isinstance(output, Say) for output in outputs):
            self._events.put_nowait({"type": "response.output_audio.delta", "delta": VOICE})


class LongGreetingModel(ListeningModel):
    """Its greeting comes with half a second of voice, so there is time to talk over it."""

    def _emit(self, outputs: list) -> None:
        if self._response_counter == 0:
            half_second = base64.b64encode(bytes(24000)).decode()  # PCM16 at 24 kHz
            self._events.put_nowait({"type": "response.output_audio.delta", "delta": half_second})
        super()._emit(outputs)


@pytest.fixture(autouse=True)
def no_greeting_margin(monkeypatch: pytest.MonkeyPatch) -> None:
    """The agent listens as soon as its (tiny) test greeting has played."""
    monkeypatch.setattr(realtime_session, "_GREETING_MARGIN_SECONDS", 0.0)


@pytest.fixture
def model() -> Iterator[list[ListeningModel]]:
    made: list[ListeningModel] = []
    yield made
    browser_call.use_connector_factory(None)


def use_model(
    holder: list[ListeningModel], script: list[list], kind: type[ListeningModel] = ListeningModel
) -> ListeningModel:
    fake = kind(script)
    holder.append(fake)
    browser_call.use_connector_factory(lambda settings: fake.connector())
    return fake


def token(db: Session, role: AppRole = AppRole.CAMPAIGN_COORDINATOR) -> str:
    user = add_user(db, role)
    return create_token(user.user_id, user.role.value)


def patient(db: Session, running: dict[str, object], role: AppRole = AppRole.CAMPAIGN_COORDINATOR):
    return {"token": token(db, role), "campaign_member_id": running["member"].campaign_member_id}


def call(
    client: TestClient,
    start: dict,
    lines: list[str],
    *,
    hang_up: bool = True,
    over_the_greeting: tuple[str, ...] = (),
    greeting_plays: float = 0.2,
) -> list[dict]:
    """Starts a call, waits for the agent's greeting as a person would, says each line, then hangs
    up; returns every message the page received. `over_the_greeting`: said before the greeting."""
    received: list[dict] = []
    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "start", **start})
        first = socket.receive_json()
        received.append(first)
        if first["type"] == "error":
            return received
        for line in over_the_greeting:
            socket.send_json(spoken(line))
        while True:  # the greeting
            message = socket.receive_json()
            received.append(message)
            if message["type"] == "transcript" and message["speaker"] == "agent":
                break
        time.sleep(greeting_plays)  # it finishes playing
        for line in lines:
            socket.send_json(spoken(line))
        if hang_up:
            socket.send_json({"type": "hang_up"})
        while True:
            message = socket.receive_json()
            received.append(message)
            if message["type"] == "ended":
                return received


def converse(
    client: TestClient, start: dict, lines: list[str], *, hang_up: bool = False
) -> list[dict]:
    """Like `call`, but the way a person talks: each line is said once the agent has answered the
    last one. Returns every message the page received, up to "ended"."""
    received: list[dict] = []
    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "start", **start})
        received.append(socket.receive_json())
        if received[0]["type"] == "error":
            return received

        def agent_spoke() -> bool:
            while True:
                message = socket.receive_json()
                received.append(message)
                if message["type"] == "ended":
                    return False
                if message["type"] == "transcript" and message["speaker"] == "agent":
                    return True

        if not agent_spoke():  # the greeting
            return received
        time.sleep(0.2)  # it finishes playing
        for line in lines:
            socket.send_json(spoken(line))
            if not agent_spoke():
                return received
        if hang_up:
            socket.send_json({"type": "hang_up"})
        while received[-1]["type"] != "ended":
            received.append(socket.receive_json())
    return received


def agent_lines(messages: list[dict]) -> list[str]:
    return [text for speaker, text in transcript(messages) if speaker == "agent"]


VERIFIED = [
    [Say(IDENTITY_QUESTION)],
    [Tool("verify_identity", {"date_of_birth": "May 17th 1960"})],
]
VERIFIED_LINES = ["yes this is Alex", "May 17th 1960"]


def transcript(messages: list[dict]) -> list[tuple[str, str]]:
    return [(m["speaker"], m["text"]) for m in messages if m["type"] == "transcript"]


def saved(db: Session, messages: list[dict]) -> Conversation:
    db.expire_all()
    return db.get(Conversation, messages[0]["conversation_id"])


# ------------------------------------------------------------ the browser line itself
@pytest.mark.asyncio
async def test_the_browser_line_carries_audio_both_ways_and_closes() -> None:
    line = BrowserMediaChannel()
    await line.from_browser({"type": "audio", "audio": "AAA="})
    assert await line.receive() == PatientAudio("AAA=")
    await line.send_agent_audio("BBB=")
    await line.clear_playback()
    await line.show_transcript("patient", "yes speaking")
    await line.hang_up()
    sent = [line.outbox.get_nowait() for _ in range(4)]
    assert [m["type"] for m in sent] == ["audio", "clear", "transcript", "hang_up"]
    await line.from_browser({"type": "hang_up"})
    assert isinstance(await line.receive(), CallClosed)
    await line.from_browser({"type": "audio", "audio": 123})  # malformed: ignored
    assert line._inbox.empty()


# ------------------------------------------------------------ who may call, and whom
@pytest.mark.parametrize(
    "start, message",
    [
        ({"campaign_member_id": "x"}, "Sign in first."),
        (
            {"campaign_member_id": "x", "token": "not-a-token"},
            "Your session has ended. Sign in again.",
        ),
    ],
)
def test_a_call_needs_a_signed_in_user(
    client: TestClient, model: list, start: dict, message: str
) -> None:
    use_model(model, [])
    assert call(client, start, []) == [{"type": "error", "message": message}]


def test_staff_cannot_make_browser_calls(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    use_model(model, [])
    [reply] = call(client, patient(db, running, AppRole.STAFF), [])
    assert reply["message"] == "You do not have permission to make browser calls."


def test_the_patient_must_be_chosen_and_callable(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    use_model(model, [])
    [missing] = call(client, {"token": token(db)}, [])
    assert missing == {"type": "error", "message": "Choose the patient to call."}
    [unknown] = call(client, {"token": token(db), "campaign_member_id": "nobody"}, [])
    assert unknown == {"type": "error", "message": "Campaign member not found"}
    running["member"].workflow_status = WorkflowStatus.CLOSED  # type: ignore[attr-defined]
    db.commit()
    [closed] = call(client, patient(db, running), [])
    assert closed["type"] == "error" and "finished in this campaign" in closed["message"]


# ------------------------------------------------------------ the call, saved
def test_the_agent_books_a_real_slot_and_the_call_is_saved_like_a_chat(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    """The whole call out loud: the model only chooses the tools; the code says every step's line
    word for word, offers the days when the patient says yes, and ends the call with a goodbye."""
    slot = eye_slot(db)
    fake = use_model(
        model,
        [
            [Say(IDENTITY_QUESTION)],
            # Filler before a tool call is never played ("let me think for a moment").
            [Say("Sure, thanks for that. Let me think for a moment."),
             Tool("verify_identity", {"date_of_birth": "May 17th 1960"})],
            [Tool("save_answer", {"question_key": "aware_care_due",
                                  "patient_words": "no I didn't know"})],
            [Tool("save_answer", {"question_key": "reason_not_done",
                                  "patient_words": "not really I just forgot"})],
            SILENT,  # "yes please": the code offers the open days
            [Tool("find_appointment_slots", {"date": "2030-01-10"})],
            [Say("Just to confirm: Thursday the 10th at 10 in the morning. Shall I book it?")],
            [Tool("book_appointment", {"slot_id": slot.slot_id})],
        ],
    )
    messages = converse(
        client,
        patient(db, running),
        ["yes this is Alex", "May 17th 1960", "no I didn't know", "not really I just forgot",
         "yes please", "Thursday the 10th", "10 in the morning", "yes"],
    )

    started = messages[0]
    assert started["type"] == "started" and started["conversation_id"]
    lines = transcript(messages)
    assert ("patient", "yes this is Alex") in lines  # what the agent heard is shown as captions
    assert any(m["type"] == "audio" and m["audio"] == VOICE for m in messages)  # its voice
    assert any(m["type"] == "clear" for m in messages)  # the patient talking stops its voice
    config = fake.sent[0]["session"]["audio"]  # set up for browser audio, with speech recognition
    assert config["input"]["format"] == {"type": "audio/pcm", "rate": 24000}

    agent = agent_lines(messages)
    assert not any("think for a moment" in text for text in agent)
    assert any(text.startswith("Thanks, Alex. I'm calling from the") and
               "you may be due for a diabetic eye exam" in text and
               text.endswith("Did you know it was due?") for text in agent)
    assert f"Okay. {REASON_QUESTION}" in agent
    assert f"Got it. {BOOK_QUESTION}" in agent
    assert any(text.startswith("The next open day is Thursday") for text in agent)  # code's offer
    # Booked: no reminder question; the booked time, then goodbye, and the call ends.
    assert agent[-1].startswith("You're all set for Thursday, January 10th at 10 in the morning")
    assert agent[-1].endswith("Thanks so much, Alex. Take care, goodbye.")
    assert not any("reminder" in text.lower() for text in agent)
    assert any(m["type"] == "hang_up" for m in messages)  # the code ended the call

    conversation = saved(db, messages)
    assert conversation.channel == "browser_call"
    assert conversation.outcome_status is OutcomeStatus.APPOINTMENT_SCHEDULED
    assert conversation.ended_at is not None and conversation.verification_passed_at
    [appointment] = db.scalars(select(Appointment)).all()
    assert appointment.slot_id == slot.slot_id
    turns = db.scalars(
        select(ConversationTurn).where(
            ConversationTurn.conversation_id == conversation.conversation_id
        )
    ).all()
    assert len(turns) >= 5
    ended = messages[-1]
    assert ended["type"] == "ended"
    assert ended["summary"]["outcome_status"] == "appointment_scheduled"
    assert ended["summary"]["appointment"]
    assert "filler_dropped" in ended["summary"]["safety_interventions"]


def _clinic_slot(db: Session, day: date, hour: int) -> AppointmentSlot:
    slot = AppointmentSlot(
        appointment_date=day,
        start_time=time_of_day(hour),
        end_time=time_of_day(hour, 30),
        provider_name="Dr. Chen",
        location="Northside Primary Care, 45 Oak Avenue",
        service="eye_exam",
    )
    db.add(slot)
    db.commit()
    return slot


def test_the_booking_follows_only_the_patients_own_day_and_time(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    """A real call (Dana, 1 Dec): the patient said "Tuesday the third" (the 3rd was a Thursday)
    and "three in the afternoon", and 2 PM was booked. Now a weekday and a date that disagree are
    asked about, a spoken time is understood, and the time the patient said is the one booked,
    whatever slot the model passes."""
    thursday, tuesday = date(2030, 1, 10), date(2030, 1, 15)
    slots = {hour: _clinic_slot(db, thursday, hour) for hour in (9, 11, 14, 15)}
    _clinic_slot(db, tuesday, 9)
    use_model(
        model,
        [
            [Say(IDENTITY_QUESTION)],
            [Tool("verify_identity", {"date_of_birth": "May 17th 1960"})],
            [Tool("save_answer", {"question_key": "aware_care_due", "patient_words": "yes"})],
            [Tool("save_answer", {"question_key": "reason_not_done",
                                  "patient_words": "I was just a bit busy"})],
            SILENT,  # "yes": the code offers the open days
            [Tool("find_appointment_slots", {"date": "2030-01-10"})],  # the model guesses Thursday
            [Tool("find_appointment_slots", {"date": "2030-01-10"})],
            [Say("Just to confirm: Thursday the 10th at 3 in the afternoon. Shall I book it?")],
            [Tool("book_appointment", {"slot_id": slots[14].slot_id})],  # the model's wrong slot
        ],
    )
    messages = converse(
        client,
        patient(db, running),
        ["yes this is Alex", "May 17th 1960", "yes", "I was just a bit busy", "yes",
         "Tuesday the tenth works.", "Thursday the tenth", "Three in the afternoon.", "Yes."],
    )

    agent = agent_lines(messages)
    assert ("Just to check: the 10th is a Thursday, so did you mean Thursday the 10th or Tuesday "
            "the 15th?") in agent
    [appointment] = db.scalars(select(Appointment)).all()
    assert appointment.slot_id == slots[15].slot_id  # 3 PM, as the patient said
    assert agent[-1].startswith("You're all set for Thursday, January 10th at 3 in the afternoon")
    assert not any("reminder" in text.lower() for text in agent)


def test_nothing_is_booked_when_the_patient_named_no_time(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    thursday = date(2030, 1, 10)
    slots = {hour: _clinic_slot(db, thursday, hour) for hour in (9, 11)}
    use_model(
        model,
        [
            [Say(IDENTITY_QUESTION)],
            [Tool("verify_identity", {"date_of_birth": "May 17th 1960"})],
            [Tool("save_answer", {"question_key": "aware_care_due", "patient_words": "yes"})],
            [Tool("save_answer", {"question_key": "reason_not_done",
                                  "patient_words": "I just forgot"})],
            SILENT,
            [Tool("find_appointment_slots", {"date": "2030-01-10"})],
            [Tool("book_appointment", {"slot_id": slots[9].slot_id})],  # the model picks for them
        ],
    )
    messages = converse(
        client,
        patient(db, running),
        ["yes this is Alex", "May 17th 1960", "yes", "I just forgot", "yes", "Thursday",
         "whatever you think is best"],
        hang_up=True,
    )
    assert db.scalars(select(Appointment)).all() == []
    assert "Which of those times would you like?" in agent_lines(messages)


def test_a_barrier_a_booking_cannot_solve_goes_to_a_care_navigator_on_the_worklist(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    """No ride to the clinic, and a booking wouldn't help: the code hands it to a care navigator
    (a Worklist item), says so, and ends the call. It never drifts into offering a callback."""
    use_model(
        model,
        [
            *VERIFIED,
            [Tool("save_answer", {"question_key": "aware_care_due",
                                  "patient_words": "yes I knew"})],
            [Tool("save_answer", {"question_key": "reason_not_done",
                                  "patient_words": "I have no ride to the clinic"})],
            SILENT,  # "no": the code hands it over
        ],
    )
    messages = converse(
        client,
        patient(db, running),
        [*VERIFIED_LINES, "yes I knew", "I have no ride to the clinic",
         "no I really can't get there"],
    )
    agent = agent_lines(messages)
    assert BARRIER_QUESTION in agent
    assert agent[-1] == (
        "I understand. A care navigator from our team will call you to help with that. "
        "Thanks so much, Alex. Take care, goodbye."
    )
    assert not any("call back" in text or "call you back" in text for text in agent[:-1])
    assert any(m["type"] == "hang_up" for m in messages)
    assert messages[-1]["summary"]["outcome"] == "escalated"
    assert messages[-1]["summary"]["barriers"] == ["transportation"]
    codes = set(db.scalars(select(CallOutcome.outcome_code)))
    assert {"BARRIER_TRANSPORTATION", "ESCALATE_CARE_COORDINATOR"} <= codes
    assert db.scalars(select(WorklistItem)).all()  # a person picks it up


def test_busy_at_the_booking_question_gets_a_callback_at_the_time_they_name(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    use_model(
        model,
        [
            *VERIFIED,
            [Tool("save_answer", {"question_key": "aware_care_due", "patient_words": "yes I did"})],
            [Tool("save_answer", {"question_key": "reason_not_done",
                                  "patient_words": "nothing really"})],
            SILENT,  # "not right now, I'm busy": the code asks when to call back
            [Tool("request_callback", {"preferred_time": "Monday at 2 pm"})],
        ],
    )
    messages = converse(
        client,
        patient(db, running),
        [*VERIFIED_LINES, "yes I did", "nothing really", "not right now, I'm busy",
         "Monday at 2 pm"],
    )
    agent = agent_lines(messages)
    assert CALLBACK_QUESTION in agent
    assert agent[-1].startswith("We'll call you back on Monday") and agent[-1].endswith("goodbye.")
    assert any(m["type"] == "hang_up" for m in messages)
    assert messages[-1]["summary"]["callback"]


def test_a_question_the_patient_already_answered_is_never_asked_again_out_loud(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    use_model(
        model,
        [
            *VERIFIED,
            [Say("Sure. Did you know it was due?")],  # asked again: blocked before it is played
            [Tool("save_answer", {"question_key": "aware_care_due",
                                  "patient_words": "no I didn't know"})],
        ],
    )
    messages = converse(client, patient(db, running), [*VERIFIED_LINES, "no I didn't know"],
                        hang_up=True)
    agent = agent_lines(messages)
    assert "Sure. Did you know it was due?" not in agent
    assert agent[-1] == f"Okay. {REASON_QUESTION}"
    assert "repeated_question_blocked" in messages[-1]["summary"]["safety_interventions"]


def test_the_code_answers_a_busy_patient_and_saves_the_outcome(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    use_model(model, [[], []])
    messages = call(client, patient(db, running), ["sorry I'm busy", "actually go ahead"])
    agent = [text for speaker, text in transcript(messages) if speaker == "agent"]
    assert IDENTITY_QUESTION in agent
    assert not any("birth" in text for text in agent[: agent.index(IDENTITY_QUESTION)])
    assert saved(db, messages).ended_at is not None


def test_an_emergency_ends_the_call_and_reaches_the_worklist(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    use_model(model, [[Say("(the model's own words)")]])
    messages = call(client, patient(db, running), ["I have chest pain"], hang_up=False)
    agent = [text for speaker, text in transcript(messages) if speaker == "agent"]
    assert SafetyMessages("911", "").emergency().split(" I'm alerting")[0] in " ".join(agent)
    assert any(m["type"] == "hang_up" for m in messages)
    assert messages[-1]["summary"]["outcome"] == "escalated"
    conversation = saved(db, messages)
    assert conversation.outcome_status is OutcomeStatus.ESCALATED
    codes = set(db.scalars(select(CallOutcome.outcome_code)))
    assert "EMERGENCY_911" in codes
    items = db.scalars(select(WorklistItem)).all()
    assert any(item.item_type is WorklistItemType.ESCALATION for item in items)


def test_talking_before_the_greeting_never_skips_it(
    client: TestClient, db: Session, model: list, running: dict[str, object]
) -> None:
    """The patient says something as the call connects: the greeting is still said first, in
    full, and what was said over it never reaches the model (so it can't jump to the date of
    birth)."""
    fake = use_model(model, [[Say(IDENTITY_QUESTION)]], LongGreetingModel)
    messages = call(
        client,
        patient(db, running),
        ["yes this is Alex"],
        over_the_greeting=("hello? hello?",),
        greeting_plays=0.8,
    )
    lines = transcript(messages)
    heard = [e for e in fake.sent if e["type"] == "input_audio_buffer.append"]
    assert [base64.b64decode(e["audio"]).decode() for e in heard] == ["yes this is Alex"]
    agent = [text for speaker, text in lines if speaker == "agent"]
    assert agent[0] == "(fixed line)"  # the approved greeting, first
    assert ("patient", "hello? hello?") not in lines
    assert agent.index(IDENTITY_QUESTION) > 0


def test_the_chat_cannot_open_a_patient_who_is_on_a_browser_call(
    client: TestClient,
    db: Session,
    coordinator_headers: Headers,
    model: list,
    running: dict[str, object],
) -> None:
    use_model(model, [])
    member_id = running["member"].campaign_member_id  # type: ignore[attr-defined]
    settings = agent_settings()
    line = BrowserMediaChannel()
    voice = live.open_voice_call(
        db, None, member_id, browser_call.engine_builder(db, line, settings)
    )
    db.commit()
    try:
        response = client.post(f"{API}/chat/threads/{member_id}/conversations",
                               headers=coordinator_headers)
        assert response.status_code == 409
        assert response.json()["error"] == "in_another_conversation"
    finally:
        live._calls.pop(voice.context.conversation_id, None)


def test_without_a_realtime_model_the_page_is_told_what_to_set_up(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, running: dict[str, object]
) -> None:
    browser_call.use_connector_factory(None)
    monkeypatch.setattr(browser_call, "is_available", lambda settings: False)
    [reply] = call(client, patient(db, running), [])
    assert reply["type"] == "error" and "AZURE_OPENAI_REALTIME_DEPLOYMENT" in reply["message"]
