"""The chat "line": the Chat screen behind the same telephony contract as the phone lines.

The realtime agent reads the patient from a `MediaChannel` and writes its replies to it,
without knowing whether the other end is a phone (audio) or a person typing (text). This is the
text version: each message typed on the Chat screen is one `PatientText`, and everything the agent
says until it hands the turn back is collected and returned to that request.

  exchange(event)   put what the patient did (a line, or hanging up) on the line, then wait until
                    the agent has finished its turn or the call is over. Returns what was said.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field

from app.telephony.contract import (
    CallClosed,
    MediaChannel,
    MediaEvent,
    Modality,
    TelephonyError,
)


@dataclass
class ChatTurn:
    replies: list[str] = field(default_factory=list)  # what the agent said, in order
    notices: list[str] = field(default_factory=list)  # notes from the code, never spoken
    ended: bool = False  # the agent hung up, or the line closed
    transferred: bool = False  # the agent handed the call to a person
    timed_out: bool = False  # the agent did not finish its turn in time


class ChatMediaChannel(MediaChannel):
    modality = Modality.TEXT

    def __init__(self) -> None:
        self._inbox: asyncio.Queue[MediaEvent] = asyncio.Queue()
        self._turn = ChatTurn()
        self._turn_done = asyncio.Event()
        self.ended = False
        self.transferred = False

    # ---- what the agent session calls
    async def receive(self) -> MediaEvent:
        return await self._inbox.get()

    async def send_agent_text(self, text: str) -> None:
        if text.strip():
            self._turn.replies.append(text.strip())

    async def send_agent_audio(self, payload: str) -> None:
        raise TelephonyError("The chat line carries text, not audio.")

    async def clear_playback(self) -> None:
        pass

    async def agent_turn_finished(self) -> None:
        self._turn_done.set()

    async def show_transcript(self, speaker: str, text: str) -> None:
        # The agent's and the patient's lines are already chat messages; only the code's notes
        # (e.g. a reply blocked by the safety check) are shown separately.
        if speaker == "system":
            self._turn.notices.append(text)

    async def hang_up(self) -> None:
        self.ended = True
        self._turn_done.set()

    async def transfer_to_human(self) -> None:
        self.ended = self.transferred = True
        self._turn_done.set()

    # ---- what the chat service calls
    async def exchange(
        self, event: MediaEvent | None, session: asyncio.Task, timeout: float
    ) -> ChatTurn:
        self._turn, self._turn_done = ChatTurn(), asyncio.Event()
        if event is not None:
            await self._inbox.put(event)
        waiter = asyncio.create_task(self._turn_done.wait())
        done, _ = await asyncio.wait({waiter, session}, timeout=timeout,
                                     return_when=asyncio.FIRST_COMPLETED)
        waiter.cancel()
        turn = self._turn
        if not done:
            turn.timed_out = True
        if self.ended or session.done():
            # Let the session finish writing its record (the safety monitor reconciles last).
            await self._inbox.put(CallClosed())
            with contextlib.suppress(asyncio.TimeoutError, Exception):
                await asyncio.wait_for(asyncio.shield(session), timeout=timeout)
            self.ended = True
        turn.ended, turn.transferred = self.ended, self.transferred
        return turn

