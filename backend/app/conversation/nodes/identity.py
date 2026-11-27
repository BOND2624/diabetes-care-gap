"""Call opening: greeting, AI disclosure, verification, purpose, always in that order.

A patient who does not want to talk now (at the greeting, or when asked for the date of birth)
is not asked for the date of birth: the agent offers callback days and times from its own call
calendar straight away and says nothing about the care gap (nobody is verified yet)."""

from app.conversation.state import CallState, CallStep, RecordedOutcome
from app.conversation.tools import CallTools
from app.outreach.enums import OutcomeStatus

MAX_VERIFICATION_ATTEMPTS = 3
CONFIRM_NUMBER = "Confirm the phone number, then resume the calls"


def handle_greeting(state: CallState, utterance: str, tools: CallTools) -> str:
    intent = tools.intent(utterance)
    if intent == "wrong_person":
        # A person confirms the number (worklist item); until then this number is not dialed.
        state.outcomes.append(
            RecordedOutcome("ESCALATE_DATA_CORRECTION", next_action=CONFIRM_NUMBER)
        )
        state.end_call(OutcomeStatus.UNREACHABLE, "WRONG_NUMBER", CONFIRM_NUMBER)
        return tools.say(state, "wrong_person")
    if intent == "third_party":
        state.end_call(OutcomeStatus.UNREACHABLE, "THIRD_PARTY_NO_CONTACT", "Retry later")
        return tools.say(state, "third_party")
    if intent == "later":
        return _callback_without_verifying(state, utterance, tools)
    state.step = CallStep.VERIFICATION
    return tools.say(state, "disclosure_and_verify")


def _identity_matches(state: CallState, spoken: dict[str, str]) -> bool:
    return (
        spoken.get("date_of_birth") == state.patient.date_of_birth.isoformat()
        and spoken.get("zip_code") == state.patient.zip_code
    )


def _callback_without_verifying(state: CallState, utterance: str, tools: CallTools) -> str:
    """They don't want to talk now: no date of birth, no care-gap details. Offer callback days and
    times from the agent's call calendar (or keep a time they named)."""
    from app.conversation.nodes.callbacks import offer_call_dates

    return offer_call_dates(state, utterance, tools)


def handle_verification(state: CallState, utterance: str, tools: CallTools) -> str:
    if _identity_matches(state, tools.model.extract(utterance, "verification")):
        state.verified = True
        state.step = CallStep.PURPOSE
        return tools.say(state, "purpose", gap_words=tools.gap_words(state))
    if tools.intent(utterance) == "later":
        return _callback_without_verifying(state, utterance, tools)

    state.failed_verifications += 1
    if state.failed_verifications >= MAX_VERIFICATION_ATTEMPTS:
        state.end_call(
            OutcomeStatus.VERIFICATION_FAILED, "VERIFICATION_FAILED", "Lock outreach for 24 hours"
        )
        return tools.say(state, "verify_failed")
    return tools.say(state, "verify_retry")
