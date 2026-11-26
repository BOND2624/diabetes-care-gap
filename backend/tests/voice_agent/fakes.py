"""A stand-in for the realtime model, from the voice-agent project's tests.

It is given a script: one list of outputs per `response.create` it receives. Each output is
`Say("text")` or `Tool("name", {...})`, so tests drive the whole agent (session, tools, safety
monitor, record) with no network.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Say:
    text: str


@dataclass(frozen=True)
class Tool:
    name: str
    arguments: dict | Callable[[list[dict]], dict] = field(default_factory=dict)   # callable: built from earlier tool results


class FakeRealtimeModel:
    """
    `responses`: one list of outputs per response.create we send.
    `unprompted`: {n: outputs} makes the model start an EXTRA response by itself right after
    our n-th response (reproduces the 'two replies to one answer' bug seen with the real model).
    """

    def __init__(self, responses: list[list[Say | Tool]], unprompted: dict[int, list] | None = None) -> None:
        self._responses = list(responses)
        self._unprompted = unprompted or {}
        self._events: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self._call_counter = 0
        self._response_counter = 0
        self._scripted_count = 0

    @property
    def tool_results(self) -> list[dict]:
        return [json.loads(e["item"]["output"]) for e in self.sent
                if e["type"] == "conversation.item.create" and e["item"]["type"] == "function_call_output"]

    def connector(self):
        @asynccontextmanager
        async def open_connection():
            yield self
        return open_connection

    async def send(self, event: dict) -> None:
        self.sent.append(event)
        if event["type"] == "response.create":
            self._emit_next_response(scripted="response" not in event)

    async def events(self):
        while True:
            yield await self._events.get()

    def _emit_next_response(self, scripted: bool) -> None:
        if scripted:
            self._scripted_count += 1
            outputs = self._responses.pop(0) if self._responses else []
        else:
            outputs = [Say("(fixed line)")]   # 'say exactly' requests: our own approved text
        self._emit(outputs)
        if scripted and self._scripted_count in self._unprompted:
            self._emit(self._unprompted.pop(self._scripted_count))

    def _emit(self, outputs: list) -> None:
        self._response_counter += 1
        response_id = f"resp_{self._response_counter}"
        self._events.put_nowait({"type": "response.created", "response": {"id": response_id}})
        for output in outputs:
            if isinstance(output, Say):
                self._events.put_nowait({"type": "response.output_text.delta", "response_id": response_id,
                                         "delta": output.text})
                self._events.put_nowait({"type": "response.output_text.done", "response_id": response_id,
                                         "text": output.text})
            else:
                self._call_counter += 1
                arguments = output.arguments(self.tool_results) if callable(output.arguments) else output.arguments
                self._events.put_nowait({"type": "response.function_call_arguments.done", "response_id": response_id,
                                         "call_id": f"fc_{self._call_counter}", "name": output.name,
                                         "arguments": json.dumps(arguments)})
        self._events.put_nowait({"type": "response.done", "response": {
            "id": response_id, "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}}})


class FailingConnector:
    """A model that cannot be reached."""

    def __call__(self):  # noqa: ANN204
        @asynccontextmanager
        async def open_connection():  # noqa: ANN202
            raise ConnectionError("model unreachable")
            yield  # pragma: no cover

        return open_connection()
