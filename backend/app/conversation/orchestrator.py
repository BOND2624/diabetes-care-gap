"""The orchestrator: plain Python that decides which step runs next.

The flow lives here and in the nodes, not in the model; the model only extracts. Each patient
line goes through the safety check first, then to the node for the current step.
"""

from collections.abc import Callable

from app.conversation.nodes import barriers, callbacks, identity, navigation, questionnaire
from app.conversation.nodes.conduct import check_conduct
from app.conversation.nodes.safety import check_safety
from app.conversation.state import CallState, CallStep, TurnRecord
from app.conversation.tools import CallTools
from app.outreach.enums import SafetyFlag

Node = Callable[[CallState, str, CallTools], str]

NODE_FOR_STEP: dict[CallStep, Node] = {
    CallStep.GREETING: identity.handle_greeting,
    CallStep.VERIFICATION: identity.handle_verification,
    CallStep.PURPOSE: questionnaire.handle_purpose,
    CallStep.QUESTIONNAIRE: questionnaire.handle_questionnaire,
    CallStep.BARRIERS: barriers.handle_barriers,
    CallStep.SLOT_SELECTION: navigation.handle_slot_selection,
    CallStep.DATE_SELECTION: navigation.handle_date_selection,
    CallStep.TIME_SELECTION: navigation.handle_time_selection,
    CallStep.READ_BACK: navigation.handle_read_back,
    CallStep.CALLBACK_DATE: callbacks.handle_callback_date,
    CallStep.CALLBACK_TIME: callbacks.handle_callback_time,
}


def start_call(state: CallState, tools: CallTools) -> str:
    greeting = tools.say(state, "greeting", first_name=state.patient.first_name)
    state.turns.append(TurnRecord(None, greeting))
    return greeting


def human_joined(state: CallState) -> None:
    """A person has taken over, so the agent stops speaking."""
    state.step = CallStep.ENDED


CHOOSING_CALLBACK = (CallStep.CALLBACK_DATE, CallStep.CALLBACK_TIME)


def handle_turn(state: CallState, utterance: str, tools: CallTools, time_up: bool = False) -> str:
    """`time_up`: the call has reached its time limit. Safety still comes first; otherwise the
    agent stops and arranges for a person to call back (unless it is already doing that)."""
    if state.step is CallStep.ENDED:
        raise ValueError("The call has ended")

    state.choices = []  # only the line about to be said may offer buttons
    safety_result = check_safety(state, utterance, tools)
    conduct_reply = None if safety_result is not None else check_conduct(state, utterance, tools)
    if safety_result is not None:
        reply, flag = safety_result
    elif conduct_reply is not None:
        reply, flag = conduct_reply, SafetyFlag.NONE
    elif (
        time_up
        and not state.time_limited
        and state.step not in (*CHOOSING_CALLBACK, CallStep.AWAITING_HUMAN)
    ):
        reply, flag = callbacks.time_limit_reached(state, tools), SafetyFlag.NONE
    else:
        reply, flag = NODE_FOR_STEP[state.step](state, utterance, tools), SafetyFlag.NONE

    state.turns.append(TurnRecord(utterance, reply, flag))
    return reply
