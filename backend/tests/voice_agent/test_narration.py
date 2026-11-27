"""Chat replies: what the agent says about what it is about to do is filler, and is dropped."""

import pytest

from app.voice_agent.realtime.session import only_narration, without_narration


@pytest.mark.parametrize(
    "reply, kept",
    [
        # Reported: said before the date-of-birth check, right before "that doesn't match".
        (
            "Thanks, I'll take that date and continue with what's next. Sorry, that doesn't match "
            "our records. Could you tell me your date of birth once more?",
            "Sorry, that doesn't match our records. Could you tell me your date of birth once more?",
        ),
        (
            "Okay, I'll use those details now. Thanks, Carlos.",
            "Thanks, Carlos.",
        ),
    ],
)
def test_narration_before_a_result_is_dropped(reply: str, kept: str) -> None:
    assert without_narration(reply) == kept


def test_a_reply_that_is_only_narration_waits_for_the_tools_answer() -> None:
    assert only_narration("Thanks, I'll take that date and continue with what's next.")


@pytest.mark.parametrize(
    "reply",
    [
        "Okay, I'll take that as a yes. Which day works for you?",
        "Thanks, Carlos. Did you know it was due?",
        "I'll connect you with someone from our care team.",
    ],
)
def test_real_answers_are_kept(reply: str) -> None:
    assert without_narration(reply) == reply
