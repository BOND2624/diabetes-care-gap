"""The approved-script agent's answer to a caller who won't give a date of birth, asks whether the
call is a scam, wants to cancel or move a visit, or is abusive. The same classifier and the same
words as the realtime agent (app/voice_agent/call_conduct.py), checked after the safety rules.
"""

import re

from app.conversation.state import CallState, CallStep, RecordedOutcome
from app.conversation.tools import CallTools
from app.core.config import get_settings
from app.outreach.enums import OutcomeStatus
from app.voice_agent.call_conduct import Conduct, classify

_PICKING = (CallStep.SLOT_SELECTION, CallStep.DATE_SELECTION, CallStep.TIME_SELECTION,
            CallStep.READ_BACK)
VISIT_CHANGE_ACTION = "Scheduling team calls to cancel or move the visit"


def _pending_question(state: CallState) -> str:
    """The question the agent was waiting on (the last '?' sentence of its latest line)."""
    if not state.turns:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", state.turns[-1].agent_utterance.strip())
    return next((s for s in reversed(sentences) if s.endswith("?")), "")


def check_conduct(state: CallState, utterance: str, tools: CallTools) -> str | None:
    """The fixed reply, or None when the line is none of these situations."""
    if state.step in (CallStep.ENDED, CallStep.AWAITING_HUMAN):
        return None
    kind = classify(utterance, verified=state.verified)
    if kind is None:
        return None
    phone = get_settings().care_team_phone
    if kind in (Conduct.ABUSE, Conduct.THREAT):
        if kind is Conduct.ABUSE and not state.abuse_warned:
            state.abuse_warned = True
            return tools.say(state, "abuse_warning")
        state.outcomes.append(
            RecordedOutcome("ESCALATE_CARE_COORDINATOR",
                            next_action="Review the call before any further call")
        )
        state.end_call(OutcomeStatus.ESCALATED, "ABUSIVE_CALL_ENDED",
                       "A person decides whether to call again")
        return tools.say(state, "abuse_goodbye", phone=phone)
    if kind is Conduct.DOUBTS_LEGITIMACY:
        question = _pending_question(state)
        return " ".join(p for p in (tools.say(state, "legitimacy", phone=phone), question) if p)
    if kind is Conduct.REFUSES_IDENTITY:
        if state.step is not CallStep.VERIFICATION:
            return None  # only an answer to the date-of-birth question
        if not state.identity_refused:
            state.identity_refused = True
            return tools.say(state, "identity_explain")
        state.end_call(OutcomeStatus.UNREACHABLE, "IDENTITY_DECLINED", "Retry later")
        return tools.say(state, "identity_declined", phone=phone)
    if not state.verified:
        state.step = CallStep.VERIFICATION  # never confirm a visit exists before identity
        return tools.say(state, "visit_change_verify_first")
    if kind is Conduct.MOVE_VISIT and state.step in _PICKING:
        return None  # choosing another time in this call: the booking steps handle it
    state.outcomes.append(RecordedOutcome("ESCALATE_SCHEDULER", next_action=VISIT_CHANGE_ACTION))
    state.end_call(OutcomeStatus.ESCALATED, "HUMAN_CALLBACK_SCHEDULED", VISIT_CHANGE_ACTION)
    return tools.say(state, "visit_cancel" if kind is Conduct.CANCEL_VISIT else "visit_move")
