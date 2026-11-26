"""Records only what the patient said. Nothing is inferred (SDOH rule)."""

from app.conversation.nodes.navigation import offer_slots
from app.conversation.state import CallState, CallStep, RecordedOutcome
from app.conversation.tools import CallTools


def ask_barrier_question(state: CallState, tools: CallTools) -> str:
    state.step = CallStep.BARRIERS
    return tools.say(state, "barrier_question")


def handle_barriers(state: CallState, utterance: str, tools: CallTools) -> str:
    barrier = tools.model.extract(utterance, "barrier")["barrier"]
    if barrier == "none":
        return offer_slots(state, tools)

    state.outcomes.append(
        RecordedOutcome(
            f"BARRIER_{barrier.upper()}",
            links_care_gap=True,
            stated_summary=utterance,
            next_action="Care coordinator to help resolve the barrier",
        )
    )
    state.outcomes.append(RecordedOutcome("ESCALATE_CARE_COORDINATOR"))
    return f"{tools.say(state, 'barrier_ack')} {offer_slots(state, tools)}"
