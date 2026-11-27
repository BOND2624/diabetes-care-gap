"""Browser calls: the realtime agent heard through the page's microphone, end to end, offline.

A stand-in realtime model "hears" the microphone: each audio chunk the page sends carries the
words it stands for, and the model answers with the transcript Azure's speech recognition would
send, then its scripted reply (and a little voice audio). So the whole path runs: page -> WebSocket
-> browser line -> agent session (safety, greeting and conduct gates, tools) -> page.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.conversation.live import browser_call
from app.core.security import create_token
from app.outreach.enums import AppRole
from app.telephony.browser import BrowserMediaChannel
from app.telephony.contract import CallClosed, PatientAudio
from app.voice_agent.greeting_gate import IDENTITY_QUESTION
from app.voice_agent.safety_messages import SafetyMessages
from tests.conftest import add_user
from tests.voice_agent.fakes import FakeRealtimeModel, Say, Tool

SOCKET = "/api/v1/browser-call/ws"
VOICE = base64.b64encode(b"\x00\x01" * 8).decode()  # a little agent audio
PATIENT = {"first_name": "Alex", "date_of_birth": "1960-05-17", "care_gap_code": "Eye"}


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
                self._emit_next_response(scripted=True)
            return
        await super().send(event)

    def _emit(self, outputs: list) -> None:
        # Spoken replies also come with voice audio, as on a real call.
        with_voice = [output for output in outputs]
        super()._emit(with_voice)
        if any(isinstance(output, Say) for output in outputs):
            self._events.put_nowait({"type": "response.output_audio.delta", "delta": VOICE})


@pytest.fixture
def model() -> Iterator[list[ListeningModel]]:
    made: list[ListeningModel] = []
    yield made
    browser_call.use_connector_factory(None)


def use_model(holder: list[ListeningModel], script: list[list]) -> ListeningModel:
    fake = ListeningModel(script)
    holder.append(fake)
    browser_call.use_connector_factory(lambda settings: fake.connector())
    return fake


def token(db: Session, role: AppRole = AppRole.CAMPAIGN_COORDINATOR) -> str:
    user = add_user(db, role)
    return create_token(user.user_id, user.role.value)


def call(client: TestClient, start: dict, lines: list[str], *, hang_up: bool = True) -> list[dict]:
    """Starts a call, says each line, then hangs up; returns every message the page received."""
    received: list[dict] = []
    with client.websocket_connect(SOCKET) as socket:
        socket.send_json({"type": "start", **start})
        first = socket.receive_json()
        received.append(first)
        if first["type"] == "error":
            return received
        for line in lines:
            socket.send_json(spoken(line))
        if hang_up:
            socket.send_json({"type": "hang_up"})
        while True:
            message = socket.receive_json()
            received.append(message)
            if message["type"] == "ended":
                return received


def transcript(messages: list[dict]) -> list[tuple[str, str]]:
    return [(m["speaker"], m["text"]) for m in messages if m["type"] == "transcript"]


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


# ------------------------------------------------------------ who may call, and with what
@pytest.mark.parametrize(
    "start, message",
    [
        ({**PATIENT}, "Sign in first."),
        ({**PATIENT, "token": "not-a-token"}, "Your session has ended. Sign in again."),
    ],
)
def test_a_call_needs_a_signed_in_user(
    client: TestClient, model: list, start: dict, message: str
) -> None:
    use_model(model, [])
    assert call(client, start, []) == [{"type": "error", "message": message}]


def test_staff_cannot_make_test_calls(client: TestClient, db: Session, model: list) -> None:
    use_model(model, [])
    [reply] = call(client, {**PATIENT, "token": token(db, AppRole.STAFF)}, [])
    assert reply == {"type": "error", "message": "You do not have permission to make test calls."}


@pytest.mark.parametrize(
    "change, message",
    [
        ({"first_name": ""}, "Enter the test patient's first name."),
        ({"date_of_birth": "17/05/1960"}, "Enter the test patient's date of birth."),
        ({"date_of_birth": "2999-01-01"}, "The date of birth must be in the past."),
        ({"care_gap_code": "XYZ"}, "Choose the care item the call is about."),
    ],
)
def test_the_test_patient_is_checked(
    client: TestClient, db: Session, model: list, change: dict, message: str
) -> None:
    use_model(model, [])
    [reply] = call(client, {**PATIENT, **change, "token": token(db)}, [])
    assert reply == {"type": "error", "message": message}


# ------------------------------------------------------------ the call
def test_the_agent_hears_the_patient_answers_out_loud_and_the_page_gets_a_summary(
    client: TestClient, db: Session, model: list
) -> None:
    fake = use_model(
        model,
        [
            [Say("Thanks. To protect your privacy, could you tell me your date of birth?")],
            [Tool("verify_identity", {"date_of_birth": "May 17th 1960"})],
            [
                Say(
                    "Thanks, Alex. Our records show you may be due for an eye exam. "
                    "Did you know it was due?"
                )
            ],
        ],
    )
    messages = call(client, {**PATIENT, "token": token(db)}, ["yes speaking", "May 17th 1960"])

    assert messages[0]["type"] == "started"
    lines = transcript(messages)
    assert ("patient", "yes speaking") in lines  # what the agent heard is shown as captions
    assert (
        "agent",
        "Thanks. To protect your privacy, could you tell me your date of birth?",
    ) in lines
    assert any(
        m["type"] == "audio" and m["audio"] == VOICE for m in messages
    )  # its voice reached the page
    assert any(
        m["type"] == "clear" for m in messages
    )  # the patient talking stops the agent's voice
    assert sum(e["type"] == "input_audio_buffer.append" for e in fake.sent) == 2
    # The realtime model was set up for browser audio: 24 kHz PCM, with speech recognition.
    config = fake.sent[0]["session"]["audio"]
    assert config["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert config["input"]["transcription"]["model"]

    ended = messages[-1]
    assert ended["type"] == "ended" and ended["summary"]["verified"] is True


def test_the_code_answers_a_busy_patient_on_a_browser_call_too(
    client: TestClient, db: Session, model: list
) -> None:
    use_model(model, [[], []])
    messages = call(
        client, {**PATIENT, "token": token(db)}, ["sorry I'm busy", "actually go ahead"]
    )
    agent = [text for speaker, text in transcript(messages) if speaker == "agent"]
    assert IDENTITY_QUESTION in agent
    assert not any("birth" in text for text in agent[: agent.index(IDENTITY_QUESTION)])


def test_an_emergency_ends_a_browser_call_with_the_fixed_911_line(
    client: TestClient, db: Session, model: list
) -> None:
    use_model(model, [[Say("(the model's own words)")]])
    messages = call(client, {**PATIENT, "token": token(db)}, ["I have chest pain"], hang_up=False)
    agent = [text for speaker, text in transcript(messages) if speaker == "agent"]
    assert SafetyMessages("911", "").emergency().split(" I'm alerting")[0] in " ".join(agent)
    assert any(m["type"] == "hang_up" for m in messages)
    assert messages[-1]["summary"]["outcome"] == "escalated"
    assert "safety_concern" in messages[-1]["summary"]["escalations"]


def test_without_a_realtime_model_the_page_is_told_what_to_set_up(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    browser_call.use_connector_factory(None)
    monkeypatch.setattr(browser_call, "is_available", lambda settings: False)
    [reply] = call(client, {**PATIENT, "token": token(db)}, [])
    assert reply["type"] == "error" and "AZURE_OPENAI_REALTIME_DEPLOYMENT" in reply["message"]
