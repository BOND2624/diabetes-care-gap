"""
The Chat's model: an Azure OpenAI chat-completions deployment (e.g. gpt-4.1-mini) behind the same
`RealtimeConnection` interface as the realtime model.

The agent session (`RealtimeAgentSession`) speaks the realtime API's events: it sends
session.update, conversation items and response.create, and reads response.* events. This class
answers those events with chat-completions requests, so the agent itself is unchanged: the same
prompt, the same code-checked tools, the same safety monitor, greeting and conduct gates and reply
filters run for the Chat as for a phone or browser call.

  session.update                    -> the system prompt and the tools (chat-completions format)
  conversation.item.create          -> a user / system message, or a tool result
  response.create                   -> one chat-completions request; its reply comes back as
                                       response.created, output_text.delta/.done, one
                                       function_call_arguments.done per tool call, response.done
  response.create "Say exactly ..." -> those words, as they are: no request (the greeting and the
                                       code's fixed lines are never reworded)
  response.cancel                   -> the request in flight is dropped
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from app.voice_agent.config import ChatModelSettings
from app.voice_agent.realtime.connection import (
    RealtimeConnection,
    RealtimeConnectionError,
    RealtimeConnector,
)

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 45
_EXACT = re.compile(r'^Say exactly the following words and nothing else: "(.*)"$', re.DOTALL)
_FAILED = object()  # put on the event queue when a request failed: events() raises


def _chat_tool(tool: dict) -> dict:
    """A realtime tool definition ({type, name, description, parameters}) in chat format."""
    function = {key: tool[key] for key in ("name", "description", "parameters") if key in tool}
    return {"type": "function", "function": function}


def _text(item: dict) -> str:
    return " ".join(part.get("text", "") for part in item.get("content", []) if part.get("text"))


class ChatCompletionsConnection:
    def __init__(self, client: httpx.AsyncClient, settings: ChatModelSettings) -> None:
        self._client = client
        self._settings = settings
        self._instructions = ""
        self._tools: list[dict] = []
        self._tool_choice = "auto"
        self._messages: list[dict] = []
        self._events: asyncio.Queue = asyncio.Queue()
        self._pending: asyncio.Task | None = None
        self._counter = 0
        self.failure: str | None = None

    # ------------------------------------------------------------------ the session -> us
    async def send(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "session.update":
            session = event.get("session", {})
            self._instructions = session.get("instructions", "")
            self._tools = [_chat_tool(tool) for tool in session.get("tools", [])]
            self._tool_choice = session.get("tool_choice", "auto")
        elif kind == "conversation.item.create":
            self._add_item(event.get("item", {}))
        elif kind == "response.create":
            self._respond(event.get("response") or {})
        elif kind == "response.cancel":
            if self._pending is not None and not self._pending.done():
                self._pending.cancel()
        # Audio events (input_audio_buffer.*) do not apply: the Chat is text only.

    def _add_item(self, item: dict) -> None:
        if item.get("type") == "message":
            role = item.get("role", "user")
            self._messages.append({"role": role if role in ("user", "system") else "user",
                                   "content": _text(item)})
        elif item.get("type") == "function_call_output":
            self._messages.append({"role": "tool", "tool_call_id": item.get("call_id", ""),
                                   "content": item.get("output", "")})

    def _respond(self, response: dict) -> None:
        self._counter += 1
        response_id = f"resp_{self._counter}"
        exact = _EXACT.match(response.get("instructions") or "")
        if exact:
            # The code's own words (the greeting): said as they are, no model involved.
            words = exact.group(1)
            self._messages.append({"role": "assistant", "content": words})
            self._emit_reply(response_id, words, [], None, announced=False)
            return
        self._pending = asyncio.create_task(self._complete(response_id))
        self._pending.add_done_callback(lambda task: self._cancelled_before_start(task, response_id))

    def _cancelled_before_start(self, task: asyncio.Task, response_id: str) -> None:
        """A request cancelled before it began never ran `_complete`, so it said nothing: answer for it,
        as the realtime API would, so the session (waiting for response.done) is never left hanging."""
        if task.cancelled():
            self._events.put_nowait({"type": "response.created", "response": {"id": response_id}})
            self._events.put_nowait({"type": "response.done",
                                     "response": {"id": response_id, "status": "cancelled"}})

    # ------------------------------------------------------------------ one request
    async def _complete(self, response_id: str) -> None:
        self._events.put_nowait({"type": "response.created", "response": {"id": response_id}})
        try:
            body = await self._request()
        except asyncio.CancelledError:
            self._events.put_nowait({"type": "response.done",
                                     "response": {"id": response_id, "status": "cancelled"}})
            return
        except Exception as error:  # unreachable, refused, malformed: the session fails safe
            logger.warning("Chat model request failed: %s", error)
            self.failure = f"The chat model could not be reached: {error}"
            self._events.put_nowait(_FAILED)
            return
        message = (body.get("choices") or [{}])[0].get("message") or {}
        text = (message.get("content") or "").strip()
        calls = message.get("tool_calls") or []
        entry: dict = {"role": "assistant", "content": text or None}
        if calls:
            entry["tool_calls"] = calls
        self._messages.append(entry)
        self._emit_reply(response_id, text, calls, body.get("usage"), announced=True)

    async def _request(self) -> dict:
        payload: dict = {
            "model": self._settings.deployment,
            "messages": [{"role": "system", "content": self._instructions}, *self._answered()],
            "temperature": self._settings.temperature,
        }
        if self._tools:
            payload.update(tools=self._tools, tool_choice=self._tool_choice, parallel_tool_calls=False)
        reply = await self._client.post(self._settings.url, json=payload,
                                        headers={"api-key": self._settings.api_key})
        reply.raise_for_status()
        return reply.json()

    def _answered(self) -> list[dict]:
        """The conversation, with an answer for every tool call: a call the session did not run (its
        response was cut off by the safety system) gets an empty result, as the API requires one."""
        answered = {m.get("tool_call_id") for m in self._messages if m["role"] == "tool"}
        messages: list[dict] = []
        for message in self._messages:
            messages.append(message)
            for call in message.get("tool_calls") or []:
                if call.get("id") not in answered:
                    messages.append({"role": "tool", "tool_call_id": call.get("id"),
                                     "content": json.dumps({"error": "not_run"})})
        # A tool result must directly follow its call: move each one up behind the call it answers.
        ordered: list[dict] = []
        results = {m["tool_call_id"]: m for m in messages if m["role"] == "tool"}
        for message in messages:
            if message["role"] == "tool":
                continue
            ordered.append(message)
            for call in message.get("tool_calls") or []:
                ordered.append(results[call.get("id")])
        return ordered

    # ------------------------------------------------------------------ us -> the session
    def _emit_reply(self, response_id: str, text: str, calls: list[dict], usage: dict | None, *,
                    announced: bool) -> None:
        """`announced`: a request already sent response.created before waiting for the model."""
        put = self._events.put_nowait
        if not announced:
            put({"type": "response.created", "response": {"id": response_id}})
        if text:
            put({"type": "response.output_text.delta", "response_id": response_id, "delta": text})
            put({"type": "response.output_text.done", "response_id": response_id, "text": text})
        for call in calls:
            function = call.get("function") or {}
            put({"type": "response.function_call_arguments.done", "response_id": response_id,
                 "call_id": call.get("id", ""), "name": function.get("name", ""),
                 "arguments": function.get("arguments") or "{}"})
        done: dict = {"id": response_id}
        if usage:
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            done["usage"] = {"input_tokens": usage.get("prompt_tokens"),
                             "output_tokens": usage.get("completion_tokens"),
                             "total_tokens": usage.get("total_tokens"),
                             "input_token_details": {"cached_tokens": cached or 0}}
        put({"type": "response.done", "response": done})

    async def events(self) -> AsyncIterator[dict]:
        while True:
            event = await self._events.get()
            if event is _FAILED:
                raise RealtimeConnectionError(self.failure or "The chat model failed.")
            yield event

    async def close(self) -> None:
        if self._pending is not None and not self._pending.done():
            self._pending.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._pending


def azure_chat_connector(settings: ChatModelSettings,
                         transport: httpx.AsyncBaseTransport | None = None) -> RealtimeConnector:
    """Opens a chat-model "connection" for one conversation. `transport`: tests answer for Azure."""

    @asynccontextmanager
    async def open_connection() -> AsyncIterator[RealtimeConnection]:
        if not settings.is_configured and transport is None:
            raise RealtimeConnectionError(
                "Chat model not configured. Set AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY and "
                "AZURE_OPENAI_CHAT_DEPLOYMENT in .env.")
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, transport=transport) as client:
            connection = ChatCompletionsConnection(client, settings)
            try:
                yield connection
            finally:
                await connection.close()

    return open_connection
