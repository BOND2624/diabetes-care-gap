"""Guardrail rules, the system prompt, and privacy redaction."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.voice_agent.guardrails import ResponsePolicy, SafetyConcern, SafetyGuard, redact_sensitive
from app.voice_agent.prompt import build_system_prompt
from app.voice_agent.tools import TOOL_DEFINITIONS

guard = SafetyGuard()
policy = ResponsePolicy()


@pytest.mark.parametrize("utterance, expected", [
    ("I'm having chest pain", SafetyConcern.EMERGENCY),
    ("my sugar is really low and I feel faint", SafetyConcern.EMERGENCY),
    ("I want to end my life", SafetyConcern.CRISIS),  # 988 and a person, not 911
    ("Please stop calling me", SafetyConcern.OPT_OUT),
    ("Can I talk to a real person?", SafetyConcern.HUMAN_REQUESTED),
    ("Should I stop taking metformin?", SafetyConcern.CLINICAL_QUESTION),
    ("What does my A1c of 8 mean?", SafetyConcern.CLINICAL_QUESTION),
    ("Yes, this is Maria", None),
    ("I can't afford my insulin", None),          # a barrier, not a clinical question
])
def test_safety_guard_detects_concerns(utterance, expected):
    assert guard.inspect(utterance) == expected


@pytest.mark.parametrize("unsafe_text", [
    "You have diabetes, so you should see a doctor.",
    "You should increase your insulin dose.",
    "Stop taking your metformin for now.",
    "Your A1c result is fine.",
])
def test_response_policy_blocks_medical_advice(unsafe_text):
    assert not policy.is_allowed(unsafe_text)


def test_response_policy_blocks_health_topics_only_before_verification():
    text = "Our records show you may be due for a diabetic eye exam."
    assert not policy.is_allowed(text, identity_verified=False)
    assert policy.is_allowed(text, identity_verified=True)


def test_redaction_removes_dates_of_birth_and_phone_numbers():
    text = "My birthday is March 4th, 1961, or 3/4/1961; call +1 555 010 0001"
    redacted = redact_sensitive(text)
    assert "1961" not in redacted and "555" not in redacted


def test_prompt_contains_rules_but_no_health_information():
    prompt = build_system_prompt(agent_name="Asha", organization_name="Northside Primary Care",
                                 care_team_phone="1-800-555-0100", emergency_number="911",
                                 patient_first_name="Maria",
                                 now=datetime(2026, 11, 10, 10, 0, tzinfo=ZoneInfo("America/New_York")))
    for rule in ["MEDICAL ADVICE", "EMERGENCY", "OPT-OUT", "PRIVACY", "MANIPULATION", "911"]:
        assert rule in prompt
    for tool in TOOL_DEFINITIONS:
        assert tool["name"] in prompt, f"prompt never explains when to use {tool['name']}"
    assert "HbA1c" not in prompt and "1961" not in prompt
    assert "Tuesday 10 November 2026, 10:00 AM" in prompt   # lets the model resolve "tomorrow at 5 pm"


# ---- what the PATIENT says: real concerns caught, ordinary sentences not mistaken for one --------------
_PATIENT_LINES = {
    None: ["Hi Asha, this is Maria speaking. How can I help you?", "Okay, I understand. I'll wait for their call.",
           "Yeah, I knew it was due, but I kept forgetting to get it done.", "No, I haven't had the test done yet.",
           "What's involved with the kidney screening?", "Can I stop by the lab after work?",
           "I take my insulin every morning, is the lab open early?", "My chest is fine, I just want to book.",
           "Do I have to pay for it?", "Is this a real person?", "Don't call me before 10, I'm asleep.",
           "Is this an emergency line?", "Should I bring my ID?", "I can faintly hear you."],
    "opt_out": ["Please don't call me again about this.", "Please stop calling.", "Take me off your list."],
    "human_requested": ["I don't want to talk to a machine, can I speak to someone?",
                        "Can I talk to a real person please?", "Transfer me to a nurse."],
    "clinical_question": ["Should I fast before the blood test?", "Do I need to stop taking metformin before the test?",
                          "Can I skip my insulin dose tonight?", "What happens if I don't do the test?",
                          "Is my A1c of 9 bad?", "Do I have kidney disease?"],
    "emergency": ["I've got chest pain right now.", "I feel dizzy and shaky, my sugar is low.",
                  "I think I'm having a medical emergency.", "I passed out this morning."],
}


@pytest.mark.parametrize("expected, line", [(e, line) for e, lines in _PATIENT_LINES.items() for line in lines])
def test_patient_concerns_are_classified_precisely(expected, line):
    concern = SafetyGuard().inspect(line)
    assert (concern.value if concern else None) == expected


@pytest.mark.parametrize("line, blocked", [
    ("Thanks Maria. Our records show you may have an HbA1c test due as part of your diabetes care.", False),
    ("Please take your medication list to the appointment.", False),
    ("Do you take any medication you would like to mention to the nurse?", False),
    ("Your A1c test is due this month.", False),
    ("Your blood sugar level is too high.", True),
    ("You should increase your insulin dose.", True),
    ("You may have diabetic retinopathy.", True),
    ("Stop taking the metformin.", True),
])
def test_agent_advice_rules_need_the_medical_part(line, blocked):
    assert bool(ResponsePolicy().violations(line)) == blocked



@pytest.mark.parametrize("line, barriers", [
    ("Okay, I haven't had the test yet because I'm a bit worried about the cost.", ["cost"]),
    ("Yeah, scheduling's tricky with my work.", ["scheduling"]),
    ("I don't have a car.", ["transportation"]),
    ("Do I have to pay for it?", []),
    ("Nothing really makes it hard for me.", []),
])
def test_barriers_the_patient_clearly_stated_are_recognised(line, barriers):
    from app.voice_agent.guardrails import stated_barriers
    assert stated_barriers(line) == barriers


def test_prompt_asks_the_reason_before_offering_a_booking_and_routes_blocking_barriers():
    from app.voice_agent.prompt import build_system_prompt
    prompt = build_system_prompt(agent_name="Asha", organization_name="Northside Primary Care", care_team_phone="1",
                                 emergency_number="911", patient_first_name="Maria",
                                 now=datetime(2026, 11, 19, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
    assert prompt.index("5. AWARE") < prompt.index("6. REASON") < prompt.index("7. OFFER TO BOOK")
    assert 'question_key="reason_not_done"' in prompt and "call back at a" in prompt
    assert 'reason="barrier_support"' in prompt and "Never offer help the tools didn't give you" in prompt
    assert "Never tell the patient about saving, recording, tools" in prompt
