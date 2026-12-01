"""The Chat on the chat model (e.g. gpt-4.1-mini): the same agent, through chat completions.

Azure is replaced by an httpx MockTransport that answers each request from a script, so the whole
path runs: Chat API -> agent session (gates, safety monitor, filters, tools) -> the adapter ->
"Azure" -> back. Each test checks what the agent sent and what the patient saw.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.conversation.live import service as live
from app.conversation.live.realtime_engine import RealtimeEngine, callback_hours
from app.outreach.models import Conversation
from app.voice_agent.config import ChatModelSettings, agent_settings
from app.voice_agent.realtime.chat_completions import (
    ChatCompletionsConnection,
    azure_chat_connector,
)
from tests.scenarios.test_chat import say, start

Headers = dict[str, str]
CHAT = ChatModelSettings("https://example.test", "test-key", "gpt-4.1-mini")
ASK_DOB = "Thanks. To protect your privacy, could you tell me your date of birth?"


def text(words: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": words}}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 20, "total_tokens": 920}}


def tool(name: str, arguments: dict, call_id: str = "call_1") -> dict:
    call = {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}
    return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}}]}


class FakeAzure:
    """Answers each chat-completions request with the next scripted reply; keeps the requests."""

    def __init__(self, replies: list[dict | int]) -> None:
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else text("Okay.")
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": {"message": "unavailable"}})
        return httpx.Response(200, json=reply)

    def body(self, index: int) -> dict:
        return json.loads(self.requests[index].content)


@pytest.fixture(autouse=True)
def no_live_calls_left() -> Iterator[None]:
    live._calls.clear()
    live.use_engine_factory(None)
    yield
    live._calls.clear()
    live.use_engine_factory(None)


def use_chat_model(replies: list[dict | int]) -> FakeAzure:
    azure = FakeAzure(replies)
    connector = azure_chat_connector(CHAT, transport=httpx.MockTransport(azure.handle))

    def make(db: Session, context):  # noqa: ANN001, ANN202
        settings = agent_settings()
        return RealtimeEngine(context, settings, callback_hours(db, settings.timezone),
                              connector=connector)

    live.use_engine_factory(make)
    return azure


def test_the_greeting_is_said_as_written_without_asking_the_model(
    client: TestClient, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    azure = use_chat_model([])
    opened = start(client, coordinator_headers, running)
    assert opened["replies"][0].startswith("Hi, this is ")
    assert azure.requests == []  # the code's fixed line needs no model


def test_the_model_gets_the_prompt_tools_and_the_whole_conversation(
    client: TestClient, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    azure = use_chat_model([text(ASK_DOB)])
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    reply = say(client, coordinator_headers, conversation_id, "yes this is me")
    assert reply["replies"] == [ASK_DOB]

    [request] = azure.requests
    assert request.headers["api-key"] == "test-key"
    assert str(request.url) == "https://example.test/openai/v1/chat/completions"
    body = azure.body(0)
    assert body["model"] == "gpt-4.1-mini" and body["temperature"] == 0.2
    assert body["messages"][0]["role"] == "system" and "# ROLE" in body["messages"][0]["content"]
    assert body["messages"][1]["role"] == "assistant"  # the greeting, as said
    assert body["messages"][-1] == {"role": "user", "content": "yes this is me"}
    names = {t["function"]["name"] for t in body["tools"]}
    assert {"verify_identity", "find_appointment_slots", "book_appointment"} <= names
    assert body["tool_choice"] == "auto" and body["parallel_tool_calls"] is False


def test_a_tool_call_runs_in_the_code_and_its_result_goes_back_to_the_model(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    purpose = "Thanks, Alex. Our records show you may be due for an eye exam. Did you know?"
    azure = use_chat_model([
        text(ASK_DOB),
        tool("verify_identity", {"date_of_birth": "May 17th 1960"}),
        text(purpose),
    ])
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    say(client, coordinator_headers, conversation_id, "yes this is me")
    reply = say(client, coordinator_headers, conversation_id, "May 17th 1960")
    assert reply["replies"] == [purpose]

    after_tool = azure.body(2)["messages"]
    call_at = next(i for i, m in enumerate(after_tool) if m.get("tool_calls"))
    result = after_tool[call_at + 1]
    assert result["role"] == "tool" and result["tool_call_id"] == "call_1"
    assert json.loads(result["content"])["verified"] is True  # checked by the code, not the model
    db.expire_all()
    assert db.get(Conversation, conversation_id).verification_passed_at is not None


def test_the_tokens_the_provider_served_from_its_prompt_cache_are_saved(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    cached = text(ASK_DOB)
    cached["usage"]["prompt_tokens_details"] = {"cached_tokens": 768}
    use_chat_model([cached])
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    say(client, coordinator_headers, conversation_id, "yes this is me")
    ended = say(client, coordinator_headers, conversation_id, "I'm having a heart attack")
    assert ended["ended"] is True
    db.expire_all()
    conversation = db.get(Conversation, conversation_id)
    assert (conversation.prompt_tokens, conversation.cached_prompt_tokens) == (900, 768)


def test_every_call_sends_the_same_prompt_start_so_the_provider_can_cache_it() -> None:
    from datetime import datetime

    from app.voice_agent.prompt import build_system_prompt

    shared = {"agent_name": "Asha", "organization_name": "Northside Primary Care",
              "care_team_phone": "555-0100", "emergency_number": "911"}
    dana = build_system_prompt(patient_first_name="Dana", now=datetime(2026, 12, 1, 9, 51),
                               **shared)
    elena = build_system_prompt(patient_first_name="Elena", now=datetime(2026, 12, 3, 14, 7),
                                **shared)
    split = dana.index("# THIS CALL")
    assert dana[:split] == elena[:split]  # the cached part: everything before THIS CALL
    assert split > 0.9 * len(dana) and "Dana" not in dana[:split]
    assert "First name: Dana" in dana[split:] and "Tuesday 01 December 2026" in dana[split:]


def test_when_the_chat_model_fails_the_patient_hears_the_fixed_line_and_the_call_ends(
    client: TestClient, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    use_chat_model([500])
    conversation_id = start(client, coordinator_headers, running)["conversation_id"]
    reply = say(client, coordinator_headers, conversation_id, "yes this is me")
    assert reply["ended"] is True
    assert any("something's gone wrong on our end" in line for line in reply["replies"])


@pytest.mark.asyncio
async def test_a_tool_call_the_session_did_not_run_still_gets_an_answer() -> None:
    """A reply cut off by the safety system leaves its tool call unanswered; the API needs one."""
    connection = ChatCompletionsConnection(httpx.AsyncClient(), CHAT)
    await connection.send({"type": "conversation.item.create", "item": {
        "type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}})
    connection._messages.append({"role": "assistant", "content": None, "tool_calls": [
        {"id": "call_9", "type": "function", "function": {"name": "end_call", "arguments": "{}"}}]})
    await connection.send({"type": "conversation.item.create", "item": {
        "type": "message", "role": "system", "content": [{"type": "input_text", "text": "note"}]}})
    messages = connection._answered()
    roles = [m["role"] for m in messages]
    assert roles == ["user", "assistant", "tool", "system"]
    assert messages[2]["tool_call_id"] == "call_9"
