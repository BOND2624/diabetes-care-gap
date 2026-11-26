"""
Realtime API message formats in ONE place.

Event names differ slightly between API versions (GA vs. preview), so each kind of
event lists all names it may arrive under. If Azure changes a name, fix it here only.
"""
from __future__ import annotations

from app.telephony.contract import AudioFormat, Modality
from app.voice_agent.config import RealtimeModelSettings

# ---- server -> us ------------------------------------------------------------------
AGENT_AUDIO_DELTA = {"response.output_audio.delta", "response.audio.delta"}
AGENT_TEXT_DELTA = {"response.output_audio_transcript.delta", "response.audio_transcript.delta",
                    "response.output_text.delta", "response.text.delta"}
AGENT_TEXT_DONE = {"response.output_text.done", "response.text.done"}
AGENT_TRANSCRIPT_DONE = {"response.output_audio_transcript.done", "response.audio_transcript.done"}
PATIENT_TRANSCRIPT_DONE = {"conversation.item.input_audio_transcription.completed"}
PATIENT_TRANSCRIPT_FAILED = {"conversation.item.input_audio_transcription.failed"}
PATIENT_STARTED_SPEAKING = {"input_audio_buffer.speech_started"}
PATIENT_STOPPED_SPEAKING = {"input_audio_buffer.speech_stopped"}
TOOL_CALL = {"response.function_call_arguments.done"}
RESPONSE_CREATED = {"response.created"}
RESPONSE_DONE = {"response.done"}
ERROR = {"error"}


# ---- us -> server ------------------------------------------------------------------
_AUDIO_FORMATS = {
    AudioFormat.PCMU_8K: {"type": "audio/pcmu"},                 # telephone audio (Twilio / Edesy)
    AudioFormat.PCM16_24K: {"type": "audio/pcm", "rate": 24000},  # browser audio: clearer, better recognition
}

# Biases speech-to-text toward what patients actually say on these calls (dates, names, short answers).
_TRANSCRIPTION_HINT = ("A patient on a healthcare phone call. Expect dates of birth such as 'June 21st 1980' or "
                       "'21-6-1980', first names, and short answers like yes, no, sure, mornings, afternoons.")


def session_update(*, instructions: str, tools: list[dict], modality: Modality,
                   audio_format: AudioFormat, voice: RealtimeModelSettings) -> dict:
    session: dict = {
        "type": "realtime",
        "instructions": instructions,
        "tools": tools,
        "tool_choice": "auto",
        "output_modalities": [modality.value],
    }
    if modality == Modality.AUDIO:
        transcription = {"model": voice.transcription_model, "prompt": _TRANSCRIPTION_HINT}
        if voice.transcription_language:
            transcription["language"] = voice.transcription_language
        turn_detection = {"type": voice.turn_detection, "create_response": True, "interrupt_response": True}
        if voice.turn_detection == "semantic_vad":
            turn_detection["eagerness"] = voice.vad_eagerness     # waits until the patient has finished a thought
        else:
            turn_detection["silence_duration_ms"] = 600
        audio_input: dict = {"format": _AUDIO_FORMATS[audio_format], "transcription": transcription,
                             "turn_detection": turn_detection}
        if voice.noise_reduction:
            audio_input["noise_reduction"] = {"type": voice.noise_reduction}
        session["audio"] = {
            "input": audio_input,
            "output": {"format": _AUDIO_FORMATS[audio_format], "voice": voice.voice},
        }
    else:
        # Text mode: no automatic turn detection. We start every response ourselves, exactly once per turn.
        session["audio"] = {"input": {"turn_detection": None}}
    return {"type": "session.update", "session": session}


def create_response(instructions: str | None = None) -> dict:
    if instructions is None:
        return {"type": "response.create"}
    return {"type": "response.create", "response": {"instructions": instructions, "tool_choice": "none"}}


def cancel_response(response_id: str | None = None) -> dict:
    if response_id:
        return {"type": "response.cancel", "response_id": response_id}
    return {"type": "response.cancel"}


def append_audio(payload: str) -> dict:
    return {"type": "input_audio_buffer.append", "audio": payload}


def user_text(text: str) -> dict:
    return {"type": "conversation.item.create",
            "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}


def system_note(text: str) -> dict:
    return {"type": "conversation.item.create",
            "item": {"type": "message", "role": "system", "content": [{"type": "input_text", "text": text}]}}


def tool_result(call_id: str, output: str) -> dict:
    return {"type": "conversation.item.create",
            "item": {"type": "function_call_output", "call_id": call_id, "output": output}}
