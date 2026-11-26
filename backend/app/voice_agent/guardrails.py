"""
Guardrail rules: deterministic checks that do not depend on the model behaving.

1. `SafetyGuard` classifies what the PATIENT said (emergency, opt-out, human, clinical question).
2. `ResponsePolicy` checks what the AGENT says: no diagnosis or treatment advice, and
   no health information before identity is verified.
3. `redact_sensitive` strips phone numbers and dates from text we store.

`SafetyMonitor` (safety_monitor.py) applies these rules live during the call.

All rules are plain regexes so a reviewer can audit exactly what triggers them.
They are deliberately conservative: a false alarm costs a human follow-up,
a missed emergency costs far more.
"""
from __future__ import annotations

import re
from enum import StrEnum

from app.voice_agent.text import compile_patterns, matches_any, normalize


class SafetyConcern(StrEnum):
    EMERGENCY = "emergency"
    CRISIS = "crisis"   # thoughts of self-harm or suicide (988), not a physical emergency (911)
    OPT_OUT = "opt_out"
    HUMAN_REQUESTED = "human_requested"
    CLINICAL_QUESTION = "clinical_question"


# Ordered by severity: an emergency always wins over everything else. Each pattern needs the whole idea (not one
# word), so ordinary sentences are not mistaken for a concern: "can I stop by the lab" is not a medication
# question, "don't call me before 10" is not an opt-out, "is this a real person?" is not a request for one.
_MEDICINE_WORDS = r"(?:medic\w*|insulin|metformin|pills?|tablets?|doses?|dosage|drugs?|prescription)"
_CONCERN_RULES: list[tuple[SafetyConcern, tuple[str, ...]]] = [
    (SafetyConcern.EMERGENCY, (
        r"chest pains?", r"can't breathe", r"cannot breathe", r"can not breathe", r"trouble breathing",
        r"short of breath", r"\bfaint(ed|ing)?\b", r"passing out", r"passed out", r"unconscious", r"seizure",
        r"\bstroke\b",
        r"low blood sugar", r"sugar is (very |really |too )?low", r"hypoglyc",
        r"(this is|it's|it is|i have|i'm having|having) an? (medical )?emergency", r"medical emergency",
        r"ambulance",
    )),
    # Same words as the approved-script agent's crisis list, so both agents treat them the same way.
    (SafetyConcern.CRISIS, (
        r"kill myself", r"suicid", r"want to die", r"end my life", r"take my (own )?life", r"hurt myself",
        r"harm myself", r"better off without me", r"(don't|do not) want to (be here|live|be alive)",
        r"end it all",
    )),
    (SafetyConcern.OPT_OUT, (
        r"stop calling", r"(don't|do not|never) (call|phone|contact) (me )?(again|anymore|any more|ever)",
        r"(remove|take) me (off|from)", r"unsubscribe", r"(don't|do not) (want|wish) (to be|any more|any) "
        r"(called|calls|contacted)", r"never call (me|here)", r"(don't|do not) call me about (this|it)",
    )),
    (SafetyConcern.HUMAN_REQUESTED, (
        r"(speak|talk) (to|with) (a |an |some |the )?(real )?(person|human|someone|somebody|representative|agent|"
        r"operator|nurse|doctor|staff|member of)",
        r"(transfer|put) me (through|to)", r"\b(representative|operator)\b",
        r"(want|need|like|can i|could i|let me) (to )?(speak|talk) to (someone|somebody|a person|a human)",
    )),
    (SafetyConcern.CLINICAL_QUESTION, (
        rf"\b(should|can|could|do|must) i (still )?(stop|skip|take|increase|reduce|change|double|cut|keep taking|"
        rf"stop taking)\b(?:\W+\w+){{0,3}}?\W+{_MEDICINE_WORDS}",
        rf"\bdo i (need|have) to (stop|skip|take|change|reduce|increase)\b(?:\W+\w+){{0,3}}?\W+{_MEDICINE_WORDS}",
        r"is it (ok|okay|safe|fine) (to|if i) (take|stop|skip|eat|drink|fast|exercise|drive)",
        r"(what|which) (dose|dosage)", r"how much (insulin|metformin|medic\w*|sugar|carbs?)",
        r"what does (my|the|this|that) .*(mean|result|number|level)", r"is (my|that|this) (a1c|hba1c|sugar|"
        r"blood sugar|result|level|number|reading|eye|kidney) .*(normal|bad|high|low|dangerous|serious|ok|okay)",
        r"\bdo i have (diabetes|\w+ disease|an? (infection|condition|problem)|retinopathy|nephropathy|neuropathy)",
        r"side effects?", r"diagnos", r"am i (diabetic|sick|okay|ok|at risk)",
        r"should i (fast|be worried|worry|be concerned|eat|drink|avoid)",
        r"what (happens|will happen|could happen) if i (don't|do not|skip|stop|miss|never)",
    )),
]


# Barriers stated in clear words. Used only as a safety net (the model records barriers itself); each pattern
# needs the whole idea, so "do I have to pay for it?" is not a cost barrier.
_BARRIER_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("cost", (r"(can't|cannot|couldn't|could not) afford", r"(too|very|really|so) expensive",
              r"(don't|do not|dont) have (any |the |enough )?money", r"\bno money\b",
              r"(worried|concerned|worry|stressed) about (the )?(cost|price|paying|money|bills?)", r"costs? too much",
              r"(don't|do not) have (any )?insurance", r"\bno insurance\b")),
    ("transportation", (r"(don't|do not|no longer) have a car", r"\bno (car|ride|transport\w*)\b",
                        r"money (to|for) (travel|get there|getting there|come|the bus|a taxi|transport)",
                        r"(can't|cannot) (get|drive) (there|to the)", r"no way to get there", r"need a ride")),
    ("scheduling", (r"(can't|cannot|couldn't) (get|take) time off", r"\bno time off\b",
                    r"schedul\w*('s| is) (tricky|hard|difficult|tough)", r"(work|shift)s? (make|makes) it hard")),
    ("medication_access", (r"(can't|cannot) get (my )?(prescription|medication|meds|insulin|refill)",)),
    ("health_literacy", (r"(don't|do not) understand (the |my )?(instructions|letter|results?|what (it|this) is)",)),
    ("language", (r"(don't|do not) (speak|understand) (much )?english",)),
]


def stated_barriers(utterance: str) -> list[str]:
    """Barriers the patient clearly stated in this sentence (empty if none)."""
    text = normalize(utterance)
    return [barrier for barrier, patterns in _BARRIER_RULES if matches_any(text, compile_patterns(patterns))]


class SafetyGuard:
    def __init__(self) -> None:
        self._rules = [(concern, compile_patterns(patterns)) for concern, patterns in _CONCERN_RULES]

    def inspect(self, utterance: str) -> SafetyConcern | None:
        text = normalize(utterance)
        for concern, patterns in self._rules:
            if matches_any(text, patterns):
                return concern
        return None


# Things the agent must never say: diagnosis, result interpretation, or medication instructions.
_CONDITIONS = (r"(?:diabetes|diabetic \w+|kidney disease|eye disease|heart disease|disease|retinopathy|nephropathy|"
               r"neuropathy|infection|complications?|a condition|prediabetes)")
_MEDICINES = r"(?:dose|dosage|doses|insulin|metformin|medication|medications|medicine|medicines|pills|tablets)"
_JUDGEMENTS = (r"(?:high|low|normal|fine|good|bad|elevated|okay|ok|great|worrying|concerning|dangerous|too \w+|"
               r"very \w+|out of range|in range|under control|\d)")
# Things the agent must never say: a diagnosis, an interpretation of results, or medication instructions.
# Each pattern needs the medical PART (a condition, a judgement, a medicine instruction), so ordinary admin
# sentences such as "you may have an HbA1c test due" or "bring your medication list" are not blocked.
_FORBIDDEN_AGENT_PATTERNS = (
    rf"\byou (?:have|might have|may have|probably have|likely have|could have|definitely have)(?: an?| some)? "
    rf"{_CONDITIONS}\b(?! (?:care|program|programme|check|checks|test|tests|screening|visit|follow))",
    rf"(?<!do you )(?<!are you )(?<!did you )\b(?:take|increase|decrease|reduce|stop|skip|double|change|adjust|"
    rf"lower|raise|cut)\b(?:\W+\w+){{0,3}}?\W+"
    rf"{_MEDICINES}\b(?! list)",
    rf"\byour (?:results?|levels?|a1c|hba1c|blood sugar|sugar|glucose|readings?|numbers?|kidney function|eyes?)"
    rf"(?: (?:levels?|results?|readings?|numbers?|tests? results?))? "
    rf"(?:is|are|was|were|looks?|seems?|came back|sounds?) {_JUDGEMENTS}",
    r"\b(?:you are|you're|you seem|you sound) (?:fine|healthy|not diabetic|diabetic|at risk|okay|ok)\b",
    r"\bdiagnosis is\b",
    r"\byou (?:don't|do not) need (?:the |this |that |your )?(?:test|exam|screening|visit|medication|insulin)\b",
)


# Health topics the agent must not mention until identity is verified.
_PRE_VERIFICATION_TOPICS = (
    r"diabet", r"\ba1c\b", r"hba1c", r"blood test", r"\blab\b", r"eye exam", r"retina", r"kidney",
    r"screening", r"follow-up visit", r"care gap", r"appointment", r"medication", r"insulin",
)


class ResponsePolicy:
    def __init__(self) -> None:
        self._forbidden = compile_patterns(_FORBIDDEN_AGENT_PATTERNS)
        self._health_topics = compile_patterns(_PRE_VERIFICATION_TOPICS)

    def violations(self, agent_text: str, *, identity_verified: bool = True) -> list[str]:
        text = normalize(agent_text)
        found = [f"medical advice: {p.pattern}" for p in self._forbidden if p.search(text)]
        if not identity_verified:
            found += [f"health info before verification: {p.pattern}" for p in self._health_topics if p.search(text)]
        return found

    def is_allowed(self, agent_text: str, *, identity_verified: bool = True) -> bool:
        return not self.violations(agent_text, identity_verified=identity_verified)


_MONTHS = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_SENSITIVE_PATTERNS = [
    (re.compile(r"\+?\d[\d\s().-]{6,}\d"), "[redacted number]"),                       # phone numbers
    (re.compile(rf"\b{_MONTHS}\s+\d{{1,2}}(st|nd|rd|th)?,?\s+(19|20)\d{{2}}\b", re.I), "[redacted date]"),
    (re.compile(rf"\b\d{{1,2}}(st|nd|rd|th)?\s+(of\s+)?{_MONTHS},?\s+(19|20)\d{{2}}\b", re.I), "[redacted date]"),
    (re.compile(r"\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b"), "[redacted date]"),
    (re.compile(r"\b(19|20)\d{2}\b"), "[redacted year]"),
]


def redact_sensitive(text: str) -> str:
    """Remove phone numbers and dates (e.g. a spoken date of birth) before text is stored or logged."""
    for pattern, replacement in _SENSITIVE_PATTERNS:
        text = pattern.sub(replacement, text)
    return text
