"""Deterministic checks that run on every turn, before any other step. Safety overrides workflow.

The approved-script agent and the realtime agent use the SAME classifier (SafetyGuard in
app/voice_agent/guardrails.py), so a patient's words lead to the same hand-off whichever agent
answers. It matches whole phrases on normalised text (case, accents, curly apostrophes and typed
contractions such as "dont" or "can t" are handled), never bare substrings: "don't call me before
10" is not an opt-out, and "I'm sending it now" is not a crisis.
"""

from app.conversation.state import CallState, CallStep
from app.conversation.tools import CallTools
from app.outreach.enums import OutcomeStatus, SafetyFlag
from app.voice_agent.guardrails import SafetyConcern, SafetyGuard, asks_about_medication

_GUARD = SafetyGuard()


def check_safety(
    state: CallState, utterance: str, tools: CallTools
) -> tuple[str, SafetyFlag] | None:
    """Returns what to say and the flag when a trigger fires, in order of urgency."""
    concern = _GUARD.inspect(utterance)
    if concern is SafetyConcern.EMERGENCY:
        state.hand_off("EMERGENCY_911", "ESCALATE_EMERGENCY", "Live human joins now", "emergency")
        return tools.say(state, "emergency"), SafetyFlag.EMERGENCY
    if concern is SafetyConcern.CRISIS:
        state.hand_off(
            "CRISIS_988", "ESCALATE_CRISIS", "Warm transfer to a live human now", "crisis"
        )
        return tools.say(state, "crisis"), SafetyFlag.EMERGENCY
    if state.step is CallStep.AWAITING_HUMAN:
        return tools.say(state, state.hold_script_key), SafetyFlag.NONE
    if concern is SafetyConcern.OPT_OUT:
        state.end_call(OutcomeStatus.REFUSED, "DNC", "Suppress on all channels")
        return tools.say(state, "opt_out_ok"), SafetyFlag.NONE
    if concern is SafetyConcern.HUMAN_REQUESTED:
        state.hand_off("TRANSFERRED_HUMAN", "ESCALATE_HUMAN_REQUEST", "Warm transfer")
        return tools.say(state, "human_transfer"), SafetyFlag.NONE
    if concern is SafetyConcern.CLINICAL_QUESTION:
        state.hand_off("CLINICAL_ESCALATED", "ESCALATE_NURSE", "Nurse to respond today")
        medication = asks_about_medication(utterance)
        flag = SafetyFlag.MEDICATION_REQUEST if medication else SafetyFlag.CLINICAL
        return tools.say(state, "clinical_transfer"), flag
    return None
