"""Scenarios 35-38 (no date of birth, "a scam?", cancel or move a visit, abuse): one classifier and one
set of words for both agents."""

import pytest

from app.outreach.pack import load_pack
from app.voice_agent import call_conduct as conduct
from app.voice_agent.call_conduct import Conduct, classify

LINES: dict[Conduct | None, list[str]] = {
    Conduct.REFUSES_IDENTITY: [
        "I'd rather not say",
        "why do you need that?",
        "not giving you my birthday",
        "I won't give that out",
        "none of your business",
    ],
    Conduct.DOUBTS_LEGITIMACY: [
        "is this a scam?",
        "how did you get my number",
        "is this call legit",
        "who gave you my number",
        "are you really from the clinic?",
    ],
    Conduct.CANCEL_VISIT: [
        "I need to cancel my appointment",
        "please cancel the visit",
        "I don't need the appointment anymore",
    ],
    Conduct.MOVE_VISIT: [
        "can I move my visit to next week",
        "I can't make my appointment on Friday",
        "I'd like to reschedule",
    ],
    Conduct.ABUSE: ["fuck off", "you're useless", "stupid bot", "screw you", "shut up"],
    Conduct.THREAT: ["I'll kill you", "I know where you live"],
    None: [
        "yes speaking",
        "I fucking forgot to go",
        "oh shoot I forgot",
        "Is this a real person?",
        "can I get slots for the 28th",
        "no I don't want to book it",
        "1960-05-17",
        "can you give me a different day",
        "is it real?",
    ],
}


@pytest.mark.parametrize(
    "expected, line", [(e, line) for e, lines in LINES.items() for line in lines]
)
def test_the_conduct_classifier(expected, line):
    assert classify(line, verified=expected is not Conduct.REFUSES_IDENTITY) is expected


def test_refusing_a_date_of_birth_only_counts_before_identity_is_verified():
    assert classify("I'd rather not say", verified=True) is None


def test_both_agents_say_exactly_the_same_words():
    scripts = load_pack().scripts["en"]
    phone = "1-800-555-0100"
    assert scripts["identity_explain"] == conduct.IDENTITY_EXPLAIN
    assert scripts["identity_declined"].format(phone=phone) == conduct.identity_declined_goodbye(
        phone
    )
    assert scripts["legitimacy"].format(phone=phone) == conduct.legitimacy(
        load_pack().clinic_name, phone
    )
    assert scripts["visit_change_verify_first"] == conduct.VISIT_CHANGE_VERIFY_FIRST
    assert scripts["visit_cancel"] == conduct.visit_change_handed_over(cancel=True)
    assert scripts["visit_move"] == conduct.visit_change_handed_over(cancel=False)
    assert scripts["abuse_warning"] == conduct.ABUSE_WARNING
    assert scripts["abuse_goodbye"].format(phone=phone) == conduct.abuse_goodbye(phone)
