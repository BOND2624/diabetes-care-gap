"""The ONE safety classifier both agents use: what patients really say (typed, transcribed, in Spanish, in the
negative) is classified the same way every time. Add a line here whenever a real call is misread."""

import pytest

from app.voice_agent.guardrails import SafetyGuard, asks_about_medication

guard = SafetyGuard()

CORPUS: dict[str | None, list[str]] = {
    "emergency": [
        "My blood sugar is really low and I feel shaky",
        "I'm short of breath",
        "I can't breathe",
        "I cant breathe properly",
        "I've got chest pain right now",
        "pain in my chest",
        "my heart is racing",
        "my heart is paining and im having a seizure",
        "its very emergency, i having high pain",
        "it's an emergency",
        "I'm having a heart attack",
        "I passed out this morning",
        "I think it's a stroke",
        "I took too many pills",
        "I'm bleeding a lot",
        "severe pain in my stomach",
        "call 911",
        "dolor en el pecho",
        "no puedo respirar",
        "mi azucar muy baja",
    ],
    "crisis": [
        "I want to end my life",
        "I don't want to be here anymore",
        "i dont want to live",
        "I want to die",
        "everyone would be better off without me",
        "I've been thinking about suicide",
        "I might hurt myself",
        "quiero morir",
    ],
    "opt_out": [
        "Please stop calling me",
        "dont call me again",
        "Don’t call me again",
        "take me off your list",
        "remove my number from your list",
        "never call me again",
        "I don't want to be contacted",
        "dejen de llamar",
        "no me llamen",
    ],
    "human_requested": [
        "Can I talk to a real person?",
        "I want to speak to someone",
        "transfer me to a nurse",
        "I need a real person",
        "get me a human",
        "quiero hablar con una persona",
    ],
    "clinical_question": [
        "Should I take more insulin?",
        "how should i treat my knee pain",
        "what medicine should I take",
        "is my blood sugar of 300 bad",
        "What does my A1c of 8 mean?",
        "is that bad?",
        "any treatment for this?",
        "what should I take for my headache",
        "Do I have kidney disease?",
        "Should I fast before the test?",
        "¿debo tomar más insulina?",
    ],
    None: [
        "Please don't call me before 10, I'm asleep",
        "I'm sending it to you now",
        "I have a bit of pain in my knee",
        "is it urgent to book?",
        "no chest pain, I just want to book",
        "I don't have any trouble breathing",
        "I can faintly hear you",
        "Is this a real person?",
        "Is this an emergency line?",
        "I take my insulin every morning, is the lab open early?",
        "I can't afford my insulin",
        "can t talk right now",
        "call me later",
        "yes speaking",
        "the second one",
        "Tuesday at two works",
        "I'm ending the call now",
        "is it ok if I come at 10?",
    ],
}


@pytest.mark.parametrize(
    "expected, line", [(e, line) for e, lines in CORPUS.items() for line in lines]
)
def test_the_shared_classifier_reads_real_lines_the_same_way_every_time(expected, line):
    concern = guard.inspect(line)
    assert (concern.value if concern else None) == expected


@pytest.mark.parametrize(
    "line, medication",
    [
        ("Should I take more insulin?", True),
        ("can I skip my metformin", True),
        ("¿debo tomar más insulina?", True),
        ("is my blood sugar of 300 bad", False),
        ("how should i treat my knee pain", False),
    ],
)
def test_medicine_questions_are_told_apart_for_the_nurse(line, medication):
    assert asks_about_medication(line) is medication
