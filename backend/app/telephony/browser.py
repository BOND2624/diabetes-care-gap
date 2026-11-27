"""The browser "line": a call made from a web page, behind the same telephony contract as a phone.

The page streams the microphone as 16-bit PCM at 24 kHz (the clearest format the realtime model
takes) and plays the agent's voice back. Everything the agent session does goes out as one JSON
message per event, which the endpoint forwards to the page:

  {"type": "audio", "audio": <base64 PCM16>}     the agent's voice
  {"type": "clear"}                             stop playing: the patient started talking
  {"type": "transcript", "speaker", "text"}     a finished line (live captions), or a system note
  {"type": "hang_up"} / {"type": "transfer"}    the agent ended the call / handed it to a person

From the page: {"type": "audio", "audio": ...} for microphone audio, {"type": "hang_up"}.
"""

from __future__ import annotations

import asyncio

from app.telephony.contract import (
    AudioFormat,
    CallClosed,
    MediaChannel,
    MediaEvent,
    Modality,
    PatientAudio,
)


class BrowserMediaChannel(MediaChannel):
    modality = Modality.AUDIO
    audio_format = AudioFormat.PCM16_24K

    def __init__(self) -> None:
        self._inbox: asyncio.Queue[MediaEvent] = asyncio.Queue()
        self.outbox: asyncio.Queue[dict] = asyncio.Queue()
        self.ended = False
        self.transferred = False

    # ---- what the agent session calls
    async def receive(self) -> MediaEvent:
        return await self._inbox.get()

    async def send_agent_audio(self, payload: str) -> None:
        await self.outbox.put({"type": "audio", "audio": payload})

    async def send_agent_text(self, text: str) -> None:
        if text.strip():
            await self.outbox.put({"type": "transcript", "speaker": "agent", "text": text.strip()})

    async def clear_playback(self) -> None:
        await self.outbox.put({"type": "clear"})

    async def show_transcript(self, speaker: str, text: str) -> None:
        await self.outbox.put({"type": "transcript", "speaker": speaker, "text": text})

    async def hang_up(self) -> None:
        self.ended = True
        await self.outbox.put({"type": "hang_up"})

    async def transfer_to_human(self) -> None:
        self.ended = self.transferred = True
        await self.outbox.put({"type": "transfer"})

    # ---- what the endpoint calls with the page's messages
    async def from_browser(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "audio" and isinstance(message.get("audio"), str):
            await self._inbox.put(PatientAudio(message["audio"]))
        elif kind == "hang_up":
            await self.close()

    async def close(self) -> None:
        """The page hung up or went away."""
        await self._inbox.put(CallClosed())
