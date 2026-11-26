"""The non-diagnostic questions from the pack. A 'yes, already done' is a lead, not evidence."""

from app.conversation.nodes.barriers import ask_barrier_question
from app.conversation.state import CallState, CallStep
from app.conversation.tools import CallTools
from app.outreach.enums import OutcomeStatus


def ask_next_question(state: CallState, tools: CallTools) -> str:
    state.step = CallStep.QUESTIONNAIRE
    return tools.say(state, tools.pack.question_keys[state.question_index])


MAX_UNCLEAR_PURPOSE_ANSWERS = 2
AGREEMENT = ("yes", "already_done")  # "I already had it" still agrees to talk about it


def handle_purpose(state: CallState, utterance: str, tools: CallTools) -> str:
    """Only a clear yes goes on to the questions. An unclear answer is asked once more, then
    handed to a person: the agent never takes silence or confusion as consent."""
    intent = tools.intent(utterance)
    if intent == "later":
        # A call books the first free time; a chat lets the patient choose from free times.
        from app.conversation.nodes.callbacks import offer_call_dates

        return offer_call_dates(state, utterance, tools)
    if intent == "no":
        state.end_call(OutcomeStatus.REFUSED, "DECLINED", "Suppress outreach for 90 days")
        return tools.say(state, "refusal_ok")
    if intent in AGREEMENT:
        return ask_next_question(state, tools)

    state.unclear_purpose_answers += 1
    if state.unclear_purpose_answers >= MAX_UNCLEAR_PURPOSE_ANSWERS:
        state.end_call(
            OutcomeStatus.CALLBACK_REQUESTED,
            "HUMAN_CALLBACK_SCHEDULED",
            "A team member calls back: the patient's answer was unclear",
        )
        return tools.say(state, "unclear_close")
    return tools.say(state, "purpose_retry")


def _reported_already_done(state: CallState, intent: str) -> bool:
    # By pack convention the first question asks whether the service is already done.
    return state.question_index == 0 and intent in ("already_done", "yes")


def handle_questionnaire(state: CallState, utterance: str, tools: CallTools) -> str:
    key = tools.pack.question_keys[state.question_index]
    state.answers[key] = utterance
    if _reported_already_done(state, tools.intent(utterance)):
        # Rule R6: the gap stays open until records confirm it.
        state.end_call(
            OutcomeStatus.COMPLETED,
            "SELF_REPORT_PENDING_VERIFICATION",
            "Retrieve records to verify completion",
        )
        return tools.say(state, "self_report_ok")

    state.question_index += 1
    if state.question_index < len(tools.pack.question_keys):
        return ask_next_question(state, tools)
    return ask_barrier_question(state, tools)
