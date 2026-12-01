"""
RealtimeAgentSession: runs ONE live call between a patient and the realtime model.

Two loops run side by side:

  patient --(MediaChannel)--> _pump_patient_to_model --> realtime model
  patient <--(MediaChannel)-- _pump_model_to_patient <-- realtime model

On the way, every piece of the conversation passes through code:
  * patient words  -> SafetyMonitor.check_patient (emergency override)
  * agent words    -> SafetyMonitor.check_agent   (blocks advice / privacy leaks)
  * tool calls     -> CallToolkit.execute         (code decides, records the result)

Turn discipline (text mode): exactly ONE agent reply per patient turn. Responses the model
starts on its own are cancelled, and multiple text blocks in one response are joined.

Voice calls (audio mode) get the same discipline, out loud:
  * each reply's audio is HELD until its transcript shows a real sentence: acknowledgements and narration
    ("Sure, thanks for that. Let me think for a moment.") are never played on their own or before a tool call,
    a question the patient already answered is re-asked, and a reply with narration in the middle is said
    again without it;
  * the line a tool returns ("say") is spoken by the code, word for word, and the call ends where the tool says
    it ends; the model only chooses the tool;
  * a yes / no / "not now" at the code's fixed questions is answered by the code (`CallToolkit.flow_gate`).
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
import time

from app.telephony.contract import (
    AudioFormat,
    CallClosed,
    MediaChannel,
    Modality,
    PatientAudio,
    PatientText,
)
from app.voice_agent.call_record import CallRecord
from app.voice_agent.domain import Disposition, EscalationReason, Speaker
from app.voice_agent.evidence import meaningful_words
from app.voice_agent.realtime import protocol
from app.voice_agent.realtime.connection import (
    RealtimeConnection,
    RealtimeConnectionError,
    RealtimeConnector,
)
from app.voice_agent.safety_messages import SafetyMessages
from app.voice_agent.safety_monitor import Intervention, InterventionKind, SafetyMonitor
from app.voice_agent.tools import CallControl, CallToolkit

logger = logging.getLogger(__name__)

# Errors that are a normal part of the conversation and need no attention.
# You spoke this many times and no transcript came back: tell you transcription is not working.
_UTTERANCES_BEFORE_TRANSCRIPT_WARNING = 2
# The model finished a turn without speaking: re-ask it this many times before a fixed line is used.
_MAX_NUDGES = 2
# An agent reply blocked by the safety system is re-asked this many times before a fixed line is used instead.
_MAX_REPHRASES = 2
# Two sentences in one reply sharing this share of their meaningful words are treated as a repeat.
_REPEAT_OVERLAP = 0.66
_MIN_WORDS_FOR_REPEAT = 3
_EXPECTED_ERROR_CODES = {"response_cancel_not_active", "conversation_already_has_active_response"}
# Code answered the caller (not a safety override): the model is told what was said and carries on.
_CALL_SYSTEM_KINDS = {InterventionKind.GREETING, InterventionKind.CONDUCT}
# Audio calls: bytes of agent audio per second of playback, to know when the greeting has been heard.
_AUDIO_BYTES_PER_SECOND = {AudioFormat.PCMU_8K: 8000, AudioFormat.PCM16_24K: 48000}
_GREETING_MARGIN_SECONDS = 0.3

# A farewell that ends the call. Stricter than the toolkit's goodbye check: "let me take care of this"
# or "have a good one" mid-sentence must not hang up on the patient.
_FAREWELL = re.compile(r"\b(good ?bye|bye now|bye[- ]bye)\b|\bbye[.!]*\s*$", re.IGNORECASE)


class RealtimeAgentSession:
    def __init__(
        self,
        *,
        channel: MediaChannel,
        record: CallRecord,
        toolkit: CallToolkit,
        monitor: SafetyMonitor,
        connector: RealtimeConnector,
        session_config: dict,
        opening_line: str,
        messages: SafetyMessages,
        max_call_seconds: int,
    ) -> None:
        self._channel = channel
        self._record = record
        self._toolkit = toolkit
        self._monitor = monitor
        self._connector = connector
        self._session_config = session_config
        self._opening_line = opening_line
        self._messages = messages
        self._max_call_seconds = max_call_seconds

        self._model: RealtimeConnection | None = None
        self._response_active = False
        self._requested_responses = 0               # responses we asked for that haven't started yet
        self._ignored_response_ids: set[str] = set()  # responses the model started on its own (text mode)
        self._reply_parts: list[str] = []           # text mode: checked text waiting to be sent as one reply
        self._agent_text = ""                       # what the agent has said so far in the current response
        self._suppressing = False                   # current response was cut off by the safety monitor
        self._queued_intervention: Intervention | None = None
        self._delivering: Intervention | None = None  # audio mode: the model is reading out our fixed line
        self._tool_results_pending = False
        self._finished = False
        self._waiting_since: float | None = None    # for measuring agent response latency
        self._utterances_without_transcript = 0     # audio calls: detects a transcription model that isn't working
        self._notices_shown: set[str] = set()
        self._rephrases = 0                         # agent replies blocked and re-asked in this call
        self._closing_control: CallControl | None = None   # how to end once the code's closing line is said
        self._last_agent_line = ""
        self._said_goodbye = False                 # the agent said farewell in this response (the call ends)
        self._spoke_since_patient = True            # text calls: has the agent said anything since the patient?
        self._nudges = 0
        # Audio calls: the greeting is always heard in full first. Until it has finished playing, the patient's
        # audio is not passed on, so talking over it can't cut it off or skip it (as on a phone line).
        self._greeting_done = channel.modality != Modality.AUDIO
        self._greeting_audio_seconds = 0.0
        self._greeting_started: float | None = None
        self._listening_from = 0.0
        # Voice calls: the code speaks tools' lines and checks each reply before it is played (see the top).
        self._speaks_lines = channel.modality == Modality.AUDIO
        self._tool_lines: list[str] = []          # tools' lines from this response, said when it is done
        self._gate = "open"                       # this response's audio: held | open | dropped | interrupted
        self._held_audio: list[str] = []
        self._heard = ""                          # what the patient heard of this response
        self._revoice: str | None = None          # a reply with narration in it: said again, cleaned

    # ------------------------------------------------------------------ lifecycle
    async def run(self) -> None:
        try:
            async with self._connector() as model:
                self._model = model
                await model.send(self._session_config)
                # The agent speaks first, always with the same approved greeting.
                await self._start_response(f'Say exactly the following words and nothing else: "{self._opening_line}"')
                await asyncio.wait_for(self._converse(), timeout=self._max_call_seconds)
        except TimeoutError:
            self._record.add_escalation(EscalationReason.UNRESOLVED_CONVERSATION, "Call reached the time limit.")
            await self._end_with_message(self._messages.time_limit_reached())
        except Exception as error:  # model unreachable, connection lost, unexpected bug: fail safe
            logger.exception("Call failed: %s", error)
            self._record.disposition = self._record.disposition or Disposition.SERVICE_FAILURE
            self._record.add_escalation(EscalationReason.UNRESOLVED_CONVERSATION, "Technical failure during the call.")
            await self._end_with_message(self._messages.technical_difficulty())
        finally:
            self._monitor.reconcile()

    async def _converse(self) -> None:
        tasks = {asyncio.create_task(self._pump_patient_to_model()),
                 asyncio.create_task(self._pump_model_to_patient())}
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()  # re-raise any error
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------------ patient -> model
    async def _pump_patient_to_model(self) -> None:
        # Keep reading until the line closes, even after the agent decided to hang up: the channel needs to
        # see the "goodbye finished playing" confirmation. Once finished, nothing is forwarded to the model.
        while True:
            event = await self._channel.receive()
            if isinstance(event, CallClosed):
                return
            if self._finished:
                continue
            if isinstance(event, PatientAudio):
                if not self._hears_patient():
                    continue  # the greeting is still playing
                await self._model.send(protocol.append_audio(event.payload))
            elif isinstance(event, PatientText):
                await self._on_patient_text(event.text)

    async def _on_patient_text(self, text: str) -> None:
        self._spoke_since_patient, self._nudges = False, 0
        self._said_goodbye = False
        await self._log_line(Speaker.PATIENT, text)
        self._waiting_since = time.perf_counter()
        # Safety first (an emergency always wins), then the greeting gate (busy, someone else, voicemail).
        intervention = (self._monitor.check_patient(text) or self._greeting_intervention(text)
                        or self._conduct_intervention(text))
        if intervention:
            if not intervention.end_call or intervention.kind in _CALL_SYSTEM_KINDS:
                # The model keeps the whole conversation, so it knows what the patient said and was told.
                await self._model.send(protocol.user_text(text))
            await self._intervene(intervention)
            return
        await self._model.send(protocol.user_text(text))
        await self._start_response()

    def _greeting_intervention(self, text: str) -> Intervention | None:
        answer = self._toolkit.greeting_gate(text)
        if answer is None:
            return None
        line, end_call = answer
        self._record.safety_interventions.append(InterventionKind.GREETING.value)
        return Intervention(InterventionKind.GREETING, line, end_call=end_call)

    def _conduct_intervention(self, text: str) -> Intervention | None:
        """Won't give a date of birth, "is this a scam?", cancel or move a visit, abuse: code answers."""
        answer = self._toolkit.conduct_gate(text)
        if answer is None:
            return None
        line, end_call = answer
        self._record.safety_interventions.append(InterventionKind.CONDUCT.value)
        return Intervention(InterventionKind.CONDUCT, line, end_call=end_call)

    # ------------------------------------------------------------------ model -> patient
    async def _pump_model_to_patient(self) -> None:
        async for event in self._model.events():
            await self._handle_model_event(event)
            if self._finished:
                return
        if not self._finished:
            raise RealtimeConnectionError("The realtime model closed the connection unexpectedly.")

    async def _handle_model_event(self, event: dict) -> None:
        kind = event.get("type", "")
        logger.debug("model event: %s", kind)
        response_id = event.get("response_id") or (event.get("response") or {}).get("id")
        if response_id in self._ignored_response_ids:     # a response we cancelled: drop everything from it
            if kind in protocol.RESPONSE_DONE:
                self._ignored_response_ids.discard(response_id)
            return

        if kind in protocol.RESPONSE_CREATED:
            await self._on_response_created(response_id)
        elif kind in protocol.AGENT_AUDIO_DELTA:
            await self._on_agent_audio(event.get("delta", ""))
        elif kind in protocol.AGENT_TEXT_DELTA:
            await self._on_agent_text_delta(event.get("delta", ""))
        elif kind in protocol.AGENT_TEXT_DONE:
            await self._on_agent_text_done(event.get("text", ""))
        elif kind in protocol.AGENT_TRANSCRIPT_DONE:
            if not self._suppressing:
                await self._on_agent_speech_done(event.get("transcript", ""))
        elif kind in protocol.PATIENT_TRANSCRIPT_DONE:
            self._utterances_without_transcript = 0
            await self._on_patient_transcript(event.get("transcript", ""))
        elif kind in protocol.PATIENT_TRANSCRIPT_FAILED:
            self._utterances_without_transcript = 0
            reason = (event.get("error") or {}).get("message", "unknown reason")
            await self._notice(f"Your speech could not be transcribed ({reason}). Check REALTIME_TRANSCRIPTION_MODEL "
                               f"in .env. Until it works, captions and safety checks on what you say are off.")
        elif kind in protocol.PATIENT_STARTED_SPEAKING:
            await self._channel.clear_playback()                   # barge-in: stop talking over the patient
            if self._gate == "held":                               # what wasn't played yet never will be
                self._held_audio, self._gate = [], "interrupted"
        elif kind in protocol.PATIENT_STOPPED_SPEAKING:
            self._waiting_since = time.perf_counter()
            self._utterances_without_transcript += 1
            if self._utterances_without_transcript >= _UTTERANCES_BEFORE_TRANSCRIPT_WARNING:
                await self._notice("Your speech is not being transcribed, so captions and safety checks on what you "
                                   "say are off. Check REALTIME_TRANSCRIPTION_MODEL in .env (a transcription "
                                   "model available in your Azure resource).")
        elif kind in protocol.TOOL_CALL:
            await self._on_tool_call(event)
        elif kind in protocol.RESPONSE_DONE:
            await self._on_response_done(event)
        elif kind in protocol.ERROR:
            error = event.get("error") or {}
            logger.warning("Realtime model reported an error: %s", error)
            if error.get("code") not in _EXPECTED_ERROR_CODES:   # e.g. cancelling a reply that had already ended
                await self._notice(f"The AI model reported an error: {error.get('message', error)}")

    async def _on_response_created(self, response_id: str | None) -> None:
        unrequested = self._requested_responses == 0
        if unrequested and self._channel.modality == Modality.TEXT and response_id:
            # In text mode only we start responses. One the model started by itself would be a
            # second reply to the same patient turn, so cancel it.
            logger.info("Cancelling a response the model started on its own (%s)", response_id)
            self._ignored_response_ids.add(response_id)
            await self._model.send(protocol.cancel_response(response_id))
            return
        self._requested_responses = max(0, self._requested_responses - 1)
        self._response_active = True   # audio mode: the server starts responses itself when the patient stops talking
        if self._speaks_lines:
            # The greeting and the code's own lines are played as they come; the model's replies are checked first.
            self._gate = "open" if (self._delivering or not self._greeting_done) else "held"
            self._held_audio, self._heard, self._revoice = [], "", None

    def _hears_patient(self) -> bool:
        return self._greeting_done and time.monotonic() >= self._listening_from

    def _count_greeting_audio(self, payload: str) -> None:
        if self._greeting_done:
            return
        if self._greeting_started is None:
            self._greeting_started = time.monotonic()
        try:
            size = len(base64.b64decode(payload))
        except (binascii.Error, ValueError):
            return
        self._greeting_audio_seconds += size / _AUDIO_BYTES_PER_SECOND.get(self._channel.audio_format, 8000)

    def _greeting_finished(self) -> None:
        """The greeting response is done: listen once its audio has finished playing."""
        if self._greeting_done:
            return
        self._greeting_done = True
        started = self._greeting_started or time.monotonic()
        self._listening_from = started + self._greeting_audio_seconds + _GREETING_MARGIN_SECONDS

    async def _on_agent_audio(self, payload: str) -> None:
        self._count_greeting_audio(payload)
        if self._suppressing or self._gate in ("dropped", "interrupted"):
            return
        if self._gate == "held":
            self._held_audio.append(payload)
            return
        self._record_latency()
        await self._channel.send_agent_audio(payload)

    async def _on_agent_text_delta(self, delta: str) -> None:
        if self._suppressing:
            return
        if not self._speaks_lines:
            self._record_latency()
        self._agent_text += delta
        if self._delivering is None:
            intervention = self._monitor.check_agent(self._agent_text)
            if intervention:
                await self._intervene(intervention, blocked_text=self._agent_text)
                return
        if self._gate == "held":
            await self._judge_reply(final=False)

    async def _on_agent_text_done(self, text: str) -> None:
        """Text mode: a checked block of text. It is sent when the whole response is done."""
        if self._suppressing:
            return
        text = (text or self._agent_text).strip()
        if self._channel.modality == Modality.AUDIO:   # audio calls: the spoken audio already went out
            await self._on_agent_speech_done(text)
            self._agent_text = ""
            return
        self._agent_text = ""
        intervention = self._monitor.check_agent(text)
        if intervention:
            await self._intervene(intervention, blocked_text=text)
            return
        repeat = self._toolkit.repeated_question(text)
        if repeat and self._rephrases < _MAX_REPHRASES:
            # Asking again what the patient already answered ("Did you know it was due?" twice). Past the
            # rephrase limit the reply goes through, so the call is never stuck.
            question, answer = repeat
            self._record.safety_interventions.append(InterventionKind.REPEATED_QUESTION.value)
            await self._intervene(Intervention(
                InterventionKind.REPEATED_QUESTION, text, end_call=False, rephrase=True,
                reason=f"it asked \"{question}\" again, but the patient already answered: \"{answer}\". Don't ask "
                       f"it again: take their answer and go on to the next question of the call"), blocked_text=text)
            return
        if text:
            self._reply_parts.append(text)

    async def _send_reply(self, *, ending: bool = False, answer_follows: bool = False) -> None:
        """Text mode: deliver everything the agent said in this response as ONE message. The code removes
        repeated sentences, adds the booked time / callback time if the agent left it out, and a goodbye
        if the call ends here."""
        if not self._reply_parts:
            return
        said, self._reply_parts = without_repeats(" ".join(self._reply_parts)), []
        reply = without_narration(said)
        if answer_follows and only_narration(said):
            return  # "let me check..." with a tool call: the answer comes in the next response
        reply = self._toolkit.apply_confirmations(reply, ending=ending)
        await self._channel.send_agent_text(reply)
        await self._log_line(Speaker.AGENT, reply)

    async def _on_patient_transcript(self, text: str) -> None:
        """Audio mode: the model's transcript of what the patient just said."""
        self._nudges = 0
        await self._log_line(Speaker.PATIENT, text)
        intervention = (self._monitor.check_patient(text) or self._greeting_intervention(text)
                        or self._conduct_intervention(text) or self._flow_intervention(text))
        if intervention:
            await self._intervene(intervention)

    def _flow_intervention(self, text: str) -> Intervention | None:
        """Voice call: yes / no / "not now" at one of the code's fixed questions: code answers and acts."""
        answer = self._toolkit.flow_gate(text)
        if answer is None:
            return None
        line, end_call, note = answer
        control = self._toolkit.pending_control
        if control:
            self._closing_control = control
        return Intervention(InterventionKind.FLOW, line, end_call=end_call, reason=note,
                            transfer=control == CallControl.TRANSFER_TO_HUMAN)

    async def _on_tool_call(self, event: dict) -> None:
        if self._suppressing:
            return
        if self._gate == "held":                  # whatever came before a tool call was a preamble: never played
            self._drop_held(filler=bool(self._agent_text.strip()))
        result = self._toolkit.execute(event.get("name", ""), event.get("arguments", "{}"))
        if self._speaks_lines and result.get("say"):
            # A voice call: the code says the tool's line itself, word for word, once this response is done.
            line = result.pop("say")
            self._tool_lines.append(line)
            ending = self._toolkit.pending_control is not None
            result["said_to_patient"] = line
            result["next"] = ("The system is saying this to the patient in your voice; never repeat it. "
                              + ("The call is ending: say nothing more." if ending else
                                 "Say nothing more now. Wait for their answer, then carry on from there."))
        await self._model.send(protocol.tool_result(event.get("call_id", ""), json.dumps(result)))
        self._tool_results_pending = True

    async def _on_response_done(self, event: dict) -> None:
        if self._gate == "held" and self._held_audio and not self._agent_text.strip():
            # Voice audio with no transcript to check (transcription of the agent's speech missing): played
            # rather than leaving the patient in silence.
            held, self._held_audio, self._gate = self._held_audio, [], "open"
            for payload in held:
                await self._channel.send_agent_audio(payload)
        self._response_active = False
        self._greeting_finished()
        self._agent_text = ""
        usage = (event.get("response") or {}).get("usage")
        if usage:
            self._record.add_token_usage(usage)

        if self._suppressing:                          # the cut-off response has stopped
            self._suppressing = False
            self._tool_results_pending = False
            self._tool_lines, self._revoice = [], None
            self._reply_parts = []                     # nothing from a blocked response reaches the patient
            intervention, self._queued_intervention = self._queued_intervention, None
            await self._resolve(intervention)
            return

        forced = self._toolkit.take_forced_line()
        if forced:
            # A tool decided the exact words (the nurse line, the emergency line): the model's own text from
            # this response is dropped, so the patient hears the approved wording only.
            self._tool_lines, self._revoice = [], None
            await self._say_forced_line(*forced)
            return

        if self._tool_lines and not self._delivering:  # a voice call: the tools' lines, said by the code
            await self._say_tool_lines()
            return

        await self._send_reply(ending=self._toolkit.pending_control is not None,
                               answer_follows=self._tool_results_pending and not self._toolkit.pending_control)
        if self._delivering:                           # our fixed line has been spoken
            intervention, self._delivering = self._delivering, None
            await self._after_delivery(intervention)
        elif self._toolkit.pending_control:            # a tool asked to hang up or transfer
            await self._close(self._toolkit.pending_control)
        elif self._said_goodbye:                       # it said goodbye but forgot end_call: the call ends
            self._said_goodbye = False
            self._toolkit.end_call()
            await self._close(self._toolkit.pending_control)
        elif self._tool_results_pending:               # let the model react to the tool results
            self._tool_results_pending = False
            self._revoice = None
            await self._start_response()
        elif self._revoice:                            # a voice reply with narration in it: said again, cleaned
            line, self._revoice = self._revoice, None
            await self._deliver(Intervention(InterventionKind.TOOL_LINE, line, end_call=bool(_FAREWELL.search(line))))
        elif self._channel.modality == Modality.TEXT and not self._spoke_since_patient:
            await self._nudge()                        # never hand the turn back in silence
        elif self._speaks_lines and self._gate == "dropped" and not self._heard:
            await self._nudge()                        # a voice reply that was only filler: the patient heard nothing
        else:
            await self._channel.agent_turn_finished()

    async def _say_forced_line(self, line: str, end_call: bool) -> None:
        self._reply_parts = []
        self._tool_results_pending = False
        if end_call:
            self._toolkit.pending_control = None
        kind = InterventionKind.EMERGENCY if end_call else InterventionKind.CLINICAL
        self._record.safety_interventions.append(kind.value)
        await self._model.send(protocol.system_note(
            f"Safety system: the patient was told \"{line}\". Do not repeat or contradict this, and never give "
            f"medical advice."))
        await self._deliver(Intervention(kind, line, end_call=end_call))

    async def _nudge(self) -> None:
        """The model finished without a word for the patient. Ask it to continue; after a few tries the code
        says a fixed line, so the patient is never left in silence (and never answers into nothing)."""
        if self._nudges < _MAX_NUDGES:
            self._nudges += 1
            # A system note, NOT response instructions: instructions would replace the agent's whole prompt.
            await self._model.send(protocol.system_note(
                "The patient is waiting for your reply. Say your next sentence to the patient now, and call any "
                "tool you need."))
            await self._start_response()
            return
        message = self._messages.nudge_failed()
        if self._speaks_lines:
            await self._deliver(Intervention(InterventionKind.TOOL_LINE, message, end_call=False))
            return
        await self._log_line(Speaker.AGENT, message)
        await self._channel.send_agent_text(message)
        await self._channel.agent_turn_finished()

    # ------------------------------------------------------------------ safety overrides
    async def _intervene(self, intervention: Intervention, blocked_text: str = "") -> None:
        if intervention.rephrase:
            # The agent slipped: keep an audit line, and have the agent say it again properly.
            await self._log_line(Speaker.SYSTEM, f"[reply blocked by the safety system ({intervention.kind.value}); "
                                                 f"the patient did not hear it]: {blocked_text}")
            await self._model.send(protocol.system_note(
                f"Safety system: your last reply was blocked because {intervention.reason}. The patient did not "
                f"hear it. Say what you need to say again WITHOUT that, then continue the call. Never give "
                f"medical advice."))
        elif intervention.kind == InterventionKind.FLOW:
            await self._model.send(protocol.system_note(
                f"Call system: the patient was told \"{intervention.message}\". Do not repeat it. {intervention.reason}"))
        elif intervention.kind in _CALL_SYSTEM_KINDS:
            await self._model.send(protocol.system_note(
                f"Call system: the caller was told \"{intervention.message}\". Do not repeat it. If the call goes "
                f"on, carry on with the identity check; never mention health before identity is verified."
                if intervention.message else "Call system: a voicemail answered. The call ends; no message is left."))
        else:
            await self._model.send(protocol.system_note(
                f"Safety system: the patient was told \"{intervention.message}\". "
                f"Do not repeat or contradict this, and never give medical advice."))
        self._held_audio = []                     # a voice reply being checked is never played now
        if self._response_active:
            self._suppressing = True
            self._queued_intervention = intervention
            await self._model.send(protocol.cancel_response())
            await self._channel.clear_playback()
        else:
            await self._resolve(intervention)

    async def _resolve(self, intervention: Intervention) -> None:
        """After a blocked reply: let the agent rephrase (a few times), otherwise say the fixed line."""
        if intervention.rephrase and self._rephrases < _MAX_REPHRASES:
            self._rephrases += 1
            await self._start_response()
        else:
            await self._deliver(intervention)

    async def _close(self, control: CallControl) -> None:
        """The agent ended the call. If it did not confirm the outcome or say goodbye, the code does it,
        with a line built from the call record (so what the patient hears always matches what was saved)."""
        if not self._toolkit.needs_closing_line(self._last_agent_line):
            await self._finish(control)
            return
        self._record.safety_interventions.append(InterventionKind.CLOSING_LINE.value)
        self._closing_control = control
        await self._deliver(Intervention(InterventionKind.CLOSING_LINE, self._toolkit.closing_line(), end_call=True))

    async def _deliver(self, intervention: Intervention) -> None:
        if not intervention.message:
            # A voicemail: nothing is said (no health information on someone's answering machine).
            await self._notice("Voicemail detected: the call ended and no message was left.")
            await self._after_delivery(intervention)
            return
        if self._channel.modality == Modality.TEXT:
            await self._log_line(Speaker.AGENT, intervention.message)
            await self._channel.send_agent_text(intervention.message)
            await self._after_delivery(intervention)
        else:
            await self._log_line(Speaker.AGENT, intervention.message)
            self._delivering = intervention   # the model voices our exact words; we wait for response.done
            await self._start_response(f'Say exactly the following words and nothing else: "{intervention.message}"')

    async def _after_delivery(self, intervention: Intervention) -> None:
        if intervention.end_call:
            default = CallControl.TRANSFER_TO_HUMAN if intervention.transfer else CallControl.HANG_UP
            await self._finish(self._closing_control or default)
        else:
            await self._channel.agent_turn_finished()

    # ------------------------------------------------------------------ voice calls: checking each reply
    async def _judge_reply(self, *, final: bool, text: str | None = None) -> None:
        """Voice call: what this response says, sentence by sentence, before the patient hears any of it.
        Acknowledgements and narration ("Sure, thanks for that. Let me check what happens next.") are held: on their
        own or before a tool call they are never played. The first real sentence opens the line (the held audio
        plays and the rest streams), unless it asks again what the patient already answered (the agent is asked
        to rephrase) or narration came before it (the reply is said again at the end, without the narration)."""
        said = self._agent_text if text is None else text
        sentences = _sentences(said)
        if not final and sentences and not re.search(r"[.!?][\"')]*\s*$", said):
            sentences = sentences[:-1]                      # the last sentence is still being spoken
        narrated = False
        for index, sentence in enumerate(sentences):
            if _ACK_ONLY.search(sentence):
                continue
            if _is_filler(sentence):
                narrated = True
                continue
            repeat = self._toolkit.repeated_question(" ".join(sentences[:index + 1])) if sentence.endswith("?") else None
            if repeat and self._rephrases < _MAX_REPHRASES:
                question, answer = repeat
                self._record.safety_interventions.append(InterventionKind.REPEATED_QUESTION.value)
                self._drop_held(filler=False)
                await self._intervene(Intervention(
                    InterventionKind.REPEATED_QUESTION, sentence, end_call=False, rephrase=True,
                    reason=f"it asked \"{question}\" again, but the patient already answered: \"{answer}\". Don't ask "
                           f"it again: take their answer and go on to the next question of the call"), blocked_text=said)
                return
            if narrated:
                if final:                                   # said again, cleaned, once the response is done
                    self._revoice = without_narration(without_repeats(said))
                    self._drop_held(filler=True)
                return
            self._gate = "open"
            held, self._held_audio = self._held_audio, []
            self._record_latency()
            for payload in held:
                await self._channel.send_agent_audio(payload)
            return
        if final:
            self._drop_held(filler=bool(sentences))

    def _drop_held(self, *, filler: bool) -> None:
        self._gate, self._held_audio = "dropped", []
        if filler and InterventionKind.FILLER_DROPPED.value not in self._record.safety_interventions:
            self._record.safety_interventions.append(InterventionKind.FILLER_DROPPED.value)

    async def _on_agent_speech_done(self, text: str) -> None:
        """Audio mode: the transcript of what this response said is complete. Only what was played is logged."""
        text = (text or self._agent_text).strip()
        if self._gate == "held":
            await self._judge_reply(final=True, text=text)
        if self._gate in ("dropped", "interrupted") or self._suppressing:
            return
        if self._delivering:
            return                                          # the code's own line: logged when it was sent
        await self._log_line(Speaker.AGENT, text)
        self._heard = f"{self._heard} {text}".strip()

    async def _say_tool_lines(self) -> None:
        """Voice call: the lines the tools returned in this response, said by the code (minus anything the
        patient already heard in it), then the call waits for the patient or ends where the tool said."""
        lines, self._tool_lines = self._tool_lines, []
        self._tool_results_pending, self._revoice = False, None
        line = unsaid(" ".join(lines), self._heard)
        control = self._toolkit.pending_control
        if control:
            self._closing_control = control
        if line and control == CallControl.HANG_UP and not _FAREWELL.search(line):
            line = f"{line} {self._messages.thanks_goodbye()}"     # the model hung up mid-flow: never without a goodbye
        if line:
            await self._deliver(Intervention(InterventionKind.TOOL_LINE, line, end_call=control is not None,
                                             transfer=control == CallControl.TRANSFER_TO_HUMAN))
        elif control:
            await self._close(control)
        else:
            await self._channel.agent_turn_finished()

    # ------------------------------------------------------------------ helpers
    async def _start_response(self, instructions: str | None = None) -> None:
        self._requested_responses += 1
        self._response_active = True
        await self._model.send(protocol.create_response(instructions))

    async def _finish(self, control: CallControl) -> None:
        if self._finished:
            return
        self._finished = True
        if control == CallControl.TRANSFER_TO_HUMAN:
            await self._channel.transfer_to_human()
        else:
            await self._channel.hang_up()

    async def _end_with_message(self, message: str) -> None:
        """Used when the model is gone: say a fixed line if we can (text mode), then hang up."""
        if self._finished:
            return
        try:
            if self._channel.modality == Modality.TEXT:
                await self._channel.send_agent_text(message)
                await self._log_line(Speaker.AGENT, message)
            await self._finish(CallControl.HANG_UP)
        except Exception:
            logger.exception("Could not end the call cleanly")

    async def _notice(self, message: str) -> None:
        """A problem the person testing should see (shown once per call), e.g. transcription not working."""
        if message in self._notices_shown:
            return
        self._notices_shown.add(message)
        logger.warning(message)
        await self._channel.show_transcript("system", message)

    async def _log_line(self, speaker: Speaker, text: str) -> None:
        """Store a finished line (redacted) and show it live on screens that support captions."""
        if not text.strip():
            return
        self._record.add_transcript(speaker, text)
        if speaker == Speaker.AGENT:
            self._last_agent_line = text
            self._spoke_since_patient = True
            if _FAREWELL.search(text):
                self._said_goodbye = True
            self._toolkit.note_agent_said(text)      # e.g. the booked time was read out: no need to add it
        await self._channel.show_transcript(speaker.value, text.strip())

    def _record_latency(self) -> None:
        if self._waiting_since is not None:
            self._record.response_times_ms.append((time.perf_counter() - self._waiting_since) * 1000)
            self._waiting_since = None


# The agent saying what it is about to do ("I'm going to verify your details now", "let me check what
# times are open", "I'll pull up the next available times"): filler in a chat, where the result follows
# straight away. The prompt forbids it; the code removes what still slips through. ("I'll connect you with
# someone from our care team" is the real transfer line, so "connect" is not a narration verb.)
_NARRATION = re.compile(
    r"^(?:(?:sure|nice|okay|ok|alright|all right|right|great|so|now|thanks|thank you|got it|i see|no problem|"
    r"perfect|i understand)[,!.]?\s+)?"
    r"(?:i'?m (?:just )?going to|i'?ll (?:just |now |quickly )?(?:try|retry|verify|check|confirm|look|get|pull|note|"
    r"record|save|follow|bring|grab|find|walk you|run|process|continue|proceed|move|go ahead|take care|see|"
    r"pass|make a note|jot|write|document|think|put|"
    r"(?:take|use) (?:that|the|this|your|those) (?:date|details|information|answer|answers))|"
    r"let me (?:just |now |quickly )?(?:check|verify|confirm|look|see|note|record|pull|take care|get|try|retry|find|"
    r"bring|grab|run|quickly|think|pass|make a note|make sure|jot|write|document|put|double[- ]check|go ahead)|"
    r"one moment|bear with me|give me (?:a|one) (?:moment|second|sec)|just a (?:moment|second|sec)|one sec(?:ond)?|"
    r"hang on|hold on)\b",
    re.IGNORECASE,
)
# Talk about the agent's own process or instructions ("I'll follow our flow", "this is a privacy step",
# "before we proceed"): never meant for the patient.
_META = re.compile(
    r"\b(?:our|the|my|this) (?:flow|process|protocol|procedure|script|playbook|instructions|system prompt)\b|"
    r"\b(?:privacy|verification|identity|next|this|booking) step\b|\bfollow (?:our|the|my)\b|"
    r"\bbefore we proceed\b|\bas you said and then\b|\bcontinue (?:with|to|on to) what'?s next\b",
    re.IGNORECASE,
)
# A sentence that is only an acknowledgement ("Okay.", "Okay, thanks for that.", "Got it!").
_ACK_ONLY = re.compile(
    r"^(?:okay|ok|alright|all right|sure|got it|no problem|i see|right|perfect|great|understood|"
    r"(?:thanks|thank you)(?: for (?:that|telling me(?: that)?|letting me know|sharing(?: that)?))?|"
    r"i understand|i hear you|of course|fair enough|no worries|that makes sense)"
    r"(?:[, ]+(?:thanks|thank you)(?: (?:for that|so much|for telling me(?: that)?|for letting me know|"
    r"for sharing(?: that)?))?)?[.!]?$",
    re.IGNORECASE,
)
_ACK_START = re.compile(r"^(?:thanks|thank you|okay|ok|got it|sure|no problem|i see)\b", re.IGNORECASE)


def _sentences(text: str) -> list[str]:
    plain = text.replace("’", "'").replace("‘", "'").strip()
    return [part for part in re.split(r"(?<=[.!?])\s+", plain) if part]


def _is_filler(sentence: str) -> bool:
    return bool(_NARRATION.search(sentence) or _META.search(sentence))


def only_narration(text: str) -> bool:
    """Nothing in the reply but narration or acknowledgements ("Okay. Let me check that."): a preamble to a
    tool call, so the real answer comes in the next response."""
    sentences = _sentences(text)
    return bool(sentences) and all(_is_filler(s) or _ACK_ONLY.search(s) for s in sentences)


def without_narration(text: str) -> str:
    """Drops sentences that only narrate what the agent is doing or talk about its own process, and a bare
    acknowledgement followed by another one ("Okay, thanks for that. Thanks, Quinn." -> "Thanks, Quinn.").
    Never empties the reply."""
    sentences = _sentences(text)
    kept = [sentence for sentence in sentences if not _is_filler(sentence)]
    if len(kept) >= 2 and _ACK_ONLY.search(kept[0]) and _ACK_START.search(kept[1]):
        kept = kept[1:]
    return " ".join(kept) if kept else text.strip()


def without_repeats(text: str) -> str:
    """'Could you tell me your date of birth? Could you tell me your date of birth?' -> said once.
    A sentence that repeats (or nearly repeats) a LATER one in the same reply is dropped; the later wording wins."""
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part]
    kept: list[str] = []
    for sentence in sentences:
        words = meaningful_words(sentence)
        kept = [earlier for earlier in kept
                if not _same_point(meaningful_words(earlier), words,
                                   both_questions=earlier.endswith("?") and sentence.endswith("?"))]
        kept.append(sentence)
    return " ".join(kept)


def _same_point(first: set[str], second: set[str], both_questions: bool = True) -> bool:
    if first == second and first:
        return True
    shorter = min(len(first), len(second))
    if not both_questions or shorter < _MIN_WORDS_FOR_REPEAT:
        return False
    return len(first & second) / shorter >= _REPEAT_OVERLAP


def unsaid(line: str, heard: str) -> str:
    """The sentences of `line` the patient has not just heard (in `heard`, or earlier in `line` itself)."""
    said = [meaningful_words(sentence) for sentence in _sentences(heard)]
    kept: list[str] = []
    for sentence in _sentences(line):
        words = meaningful_words(sentence)
        if words and any(_repeats(words, earlier) for earlier in said):
            continue
        said.append(words)
        kept.append(sentence)
    return " ".join(kept)


def _repeats(first: set[str], second: set[str]) -> bool:
    """Two sentences making the same point ("Would you like me to book it?" / "...book it for you now?")."""
    shorter = min(len(first), len(second))
    return first == second or (shorter >= 2 and len(first & second) / shorter >= _REPEAT_OVERLAP)
