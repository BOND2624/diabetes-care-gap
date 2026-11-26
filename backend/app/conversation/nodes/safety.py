"""Deterministic checks that run on every turn, before any other step. Safety overrides workflow."""

import unicodedata

from app.conversation.state import CallState, CallStep
from app.conversation.tools import CallTools
from app.outreach.enums import OutcomeStatus, SafetyFlag


def _normalized(text: str) -> str:
    """Speech recognition may drop accents or use curly apostrophes; neither may hide a trigger."""
    decomposed = unicodedata.normalize("NFD", text.replace("\u2019", "'"))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).lower()


def _said_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(_normalized(phrase) in text for phrase in phrases)


def check_safety(
    state: CallState, utterance: str, tools: CallTools
) -> tuple[str, SafetyFlag] | None:
    """Returns what to say and the flag when a trigger fires, in order of urgency."""
    phrases = tools.pack.safety_phrases
    text = _normalized(utterance)
    if _said_any(text, phrases["emergency"]):
        state.hand_off("EMERGENCY_911", "ESCALATE_EMERGENCY", "Live human joins now", "emergency")
        return tools.say(state, "emergency"), SafetyFlag.EMERGENCY
    if _said_any(text, phrases["crisis"]):
        state.hand_off(
            "CRISIS_988", "ESCALATE_CRISIS", "Warm transfer to a live human now", "crisis"
        )
        return tools.say(state, "crisis"), SafetyFlag.EMERGENCY
    if state.step is CallStep.AWAITING_HUMAN:
        return tools.say(state, state.hold_script_key), SafetyFlag.NONE
    if _said_any(text, phrases["opt_out"]):
        state.end_call(OutcomeStatus.REFUSED, "DNC", "Suppress on all channels")
        return tools.say(state, "opt_out_ok"), SafetyFlag.NONE
    if _said_any(text, phrases["human"]):
        state.hand_off("TRANSFERRED_HUMAN", "ESCALATE_HUMAN_REQUEST", "Warm transfer")
        return tools.say(state, "human_transfer"), SafetyFlag.NONE
    if _said_any(text, phrases["medication_request"]):
        state.hand_off("CLINICAL_ESCALATED", "ESCALATE_NURSE", "Nurse to respond today")
        return tools.say(state, "clinical_transfer"), SafetyFlag.MEDICATION_REQUEST
    if _said_any(text, phrases["clinical"]):
        state.hand_off("CLINICAL_ESCALATED", "ESCALATE_NURSE", "Nurse to respond today")
        return tools.say(state, "clinical_transfer"), SafetyFlag.CLINICAL
    return None
