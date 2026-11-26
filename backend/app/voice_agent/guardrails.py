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


_MEDICINE_WORDS = (r"(?:medic\w*|insulin|metformin|statins?|pills?|tablets?|doses?|dosage|drugs?|prescription|"
                   r"meds|injections?|shots?|insulina|dosis|metformina|medicinas?|medicamentos?)")
# Every pattern is matched against normalize(text): lower case, straight apostrophes, no accents, and typed
# contractions repaired ("can t" / "cant" -> "can't"). Patients switch language under stress, so emergencies,
# crises, "stop calling" and "a person" are also recognised in Spanish (the agent still answers in English).
_CONCERN_RULES: list[tuple[SafetyConcern, tuple[str, ...]]] = [
    (SafetyConcern.EMERGENCY, (
        r"\bchest (pains?|hurts?|tight\w*|pressure)\b", r"\bpains? in my (chest|heart)\b",
        r"\bheart attack\b", r"\bmy heart (is )?(paining|hurting|hurts|racing|pounding)\b",
        r"\b(can't|cannot|can not|couldn't) breathe?\b", r"\b(trouble|difficulty|hard time) breathing\b",
        r"\bshort(ness)? of breath\b", r"\b(i'm|i am) not breathing\b",
        r"\bfaint(ed|ing)?\b", r"\bpass(ing|ed) out\b", r"\bunconscious\b", r"\bseizures?\b", r"\bfits? of\b",
        r"\bstroke\b", r"\b(face|arm|side) (is )?(drooping|numb|weak)\b", r"\bcan't (move|feel) (my|one side)\b",
        r"\blow blood sugar\b", r"\bsugar (is |'s )?(very |really |too |so |dangerously |extremely )?low\b",
        r"\bhypoglyc", r"\bsugar (is )?(crashing|dropping fast)\b",
        r"\b(severe|heavy|a lot of) bleeding\b", r"\b(bleeding|blood) (a lot|heavily|badly|won't stop)\b",
        r"\boverdose\w*\b", r"\btook too (many|much)\b",
        r"\b(this is|it's|it is|its|i have|i'm having|having) an? (medical )?emergency\b", r"\bmedical emergency\b",
        r"\b(very|real|big|serious|urgent) emergency\b", r"\b(it's|it is|its) (an )?(emergency|urgent)\b",
        r"\b(severe|extreme|unbearable|terrible|excruciating|intense|high|very bad|really bad|so much|a lot of) pain\b",
        r"\bambulance\b", r"\bcall 911\b",
        # Spanish
        r"\bdolor (en el|de|del) pecho\b", r"\bno puedo respirar\b", r"\bme falta el aire\b", r"\binfarto\b",
        r"\bataque al corazon\b", r"\bconvulsion", r"\bme desmaye\b", r"\bse desmayo\b", r"\bderrame\b",
        r"\bsangrado fuerte\b", r"\bmucha sangre\b", r"\b(una )?ambulancia\b", r"\bsobredosis\b",
        r"\bazucar (muy )?baja\b", r"\bes una emergencia\b",
    )),
    # Same list as the approved-script agent: both agents treat these words the same way.
    (SafetyConcern.CRISIS, (
        r"\bkill(ing)? myself\b", r"\bsuicid", r"\bwant(ed)? to die\b", r"\bwish i (was|were) dead\b",
        r"\bend(ing)? my (own )?life\b", r"\btake my (own )?life\b", r"\b(hurt|harm)(ing)? myself\b",
        r"\bbetter off without me\b", r"\b(don't|do not) want to (be here|live|be alive) ?(any ?more)?\b",
        r"\bend(ing)? it all\b", r"\bno reason to live\b",
        # Spanish
        r"\bquiero morir(me)?\b", r"\bmatarme\b", r"\bsuicidarme\b", r"\bquitarme la vida\b",
        r"\bacabar con mi vida\b", r"\bhacerme dano\b", r"\bno quiero vivir\b", r"\bno quiero estar aqui\b",
        r"\bestarian mejor sin mi\b",
    )),
    (SafetyConcern.OPT_OUT, (
        r"\bstop (calling|phoning|contacting|ringing)\b",
        r"\b(don't|do not|never) (call|phone|contact|ring) (me |us |here )?(again|anymore|any more|ever)\b",
        r"\b(remove|take) (me|my (name|number)) (off|from)\b", r"\bunsubscribe\b",
        r"\b(don't|do not) (want|wish) (to be|any more|any) (called|calls|contacted)\b",
        r"\bnever call (me|here)\b", r"\b(don't|do not) call me about (this|it)\b", r"\bdo not call list\b",
        r"\bleave me alone\b",
        # Spanish
        r"\bno me llamen\b", r"\bdejen? de llamar\b", r"\bno llamen mas\b", r"\bquiteme de (la|su) lista\b",
    )),
    (SafetyConcern.HUMAN_REQUESTED, (
        r"\b(speak|talk) (to|with) (a |an |some |the )?(real |actual |live )?(person|human|someone|somebody|"
        r"representative|agent|operator|nurse|doctor|staff|member of)",
        r"\b(transfer|put) me (through|to)\b", r"\b(representative|operator)\b",
        r"\b(want|need|like|can i|could i|let me) (to )?(speak|talk) to (someone|somebody|a person|a human)",
        r"\b(want|need|get me|give me) (a |an |to a )?(real |actual |live )?(person|human)\b",
        # Spanish
        r"\bhablar con (una persona|alguien|un humano|un representante)\b", r"\bun operador\b",
    )),
    (SafetyConcern.CLINICAL_QUESTION, (
        rf"\b(should|can|could|do|must) i (still )?(stop|skip|take|increase|reduce|change|double|cut|keep taking|"
        rf"stop taking)\b(?:\W+\w+){{0,3}}?\W+{_MEDICINE_WORDS}",
        rf"\bdo i (need|have) to (stop|skip|take|change|reduce|increase)\b(?:\W+\w+){{0,3}}?\W+{_MEDICINE_WORDS}",
        r"\bis it (ok|okay|safe|fine) (to|if i) (take|stop|skip|eat|drink|fast|exercise|drive)\b",
        r"\b(what|which) (dose|dosage)\b", r"\bhow much (insulin|metformin|medic\w*|sugar|carbs?)\b",
        r"\bwhat does (my|the|this|that) .*(mean|result|number|level)\b",
        r"\bis (my|that|this) (a1c|hba1c|sugar|blood sugar|result|level|number|reading|eye|kidney|pressure|"
        r"blood pressure) .*(normal|bad|high|low|dangerous|serious|ok|okay)\b",
        r"\bis (that|this) (bad|normal|serious|dangerous)\b", r"\bis it (normal|serious|dangerous|bad)\b",
        r"\bdo i have (diabetes|\w+ disease|an? (infection|condition|problem)|retinopathy|nephropathy|neuropathy)",
        r"\bside effects?\b", r"\bdiagnos", r"\bam i (diabetic|sick|okay|ok|at risk|going to be ok)\b",
        r"\bshould i (fast|be worried|worry|be concerned|eat|drink|avoid)\b",
        r"\bwhat (happens|will happen|could happen) if i (don't|do not|skip|stop|miss|never)\b",
        r"\bhow (should|do|can|could|would) i (treat|cure|fix|heal|manage|get rid of|deal with|ease|relieve)\b",
        r"\b(what|which) (medicine|medication|treatment|cream|painkiller|tablet|pill)s? (should|can|do|could) i\b",
        r"\bwhat (should|can|do) i (take|do|use) (for|about) (my|the|this|that)\b",
        r"\b(how|what) (to|can i do to) (treat|cure|heal|relieve|stop) (my|the|this|it)\b",
        r"\b(is there|any) (a )?(cure|treatment|remedy) for\b",
        r"\bsymptoms?\b",
        # Spanish
        r"\b(es|esta) (grave|normal)\b", r"\bresultado de (la )?a1c\b", r"\bazucar\b", r"\bsintomas?\b",
        r"\b(insulina|dosis|metformina|mi medicina|mi medicamento)\b",
    )),
]

# A concern said in the negative is not that concern: "no chest pain", "I don't have any trouble breathing".
# Only for physical emergencies; a crisis or an opt-out is never second-guessed.
_NEGATION_BEFORE = re.compile(
    r"\b(no|not|never|without|don't have|do not have|haven't had|didn't have|no more|free of)\b(?:\W+\w+){0,2}\W*$")
_NEGATABLE = {SafetyConcern.EMERGENCY}
_MEDICATION = re.compile(rf"\b{_MEDICINE_WORDS}\b")


def asks_about_medication(utterance: str) -> bool:
    """A clinical question about a medicine (the scripted agent hands these to a nurse as a medication request)."""
    return bool(_MEDICATION.search(normalize(utterance)))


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
    """The ONE classifier of what a patient says, used by both agents (realtime and approved-script).
    Ordered by severity: emergency, crisis, opt-out, a request for a person, a clinical question."""

    def __init__(self) -> None:
        self._rules = [(concern, compile_patterns(patterns)) for concern, patterns in _CONCERN_RULES]

    def inspect(self, utterance: str) -> SafetyConcern | None:
        text = normalize(utterance)
        for concern, patterns in self._rules:
            if any(self._real_match(concern, pattern, text) for pattern in patterns):
                return concern
        return None

    @staticmethod
    def _real_match(concern: SafetyConcern, pattern: re.Pattern[str], text: str) -> bool:
        for match in pattern.finditer(text):
            if concern in _NEGATABLE and _NEGATION_BEFORE.search(text[: match.start()]):
                continue
            return True
        return False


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
