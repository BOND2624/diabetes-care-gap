"""
Evidence: what the patient ACTUALLY said in this call.

Rule: every fact the agent records about the patient (an answer, a barrier, "already done elsewhere") must be
backed by the patient's own words. The tools pass the patient's words as a quote, and this module checks the
quote against the live transcript. A quote nobody said is refused, so the model cannot invent facts.

  find(quote)          the patient line that contains the quote (light paraphrase allowed), or None
  yes_or_no(text)      "yes" / "no" / "unclear" for a yes/no question
  claims_done(text)    the patient says the care item WAS done (and does not say it wasn't)
"""
from __future__ import annotations

import re
from collections.abc import Callable

from app.voice_agent.domain import Speaker, TranscriptEntry

# A quote matches a patient line when at least this share of its meaningful words are in that line.
QUOTE_MATCH = 0.6

_NEGATIONS = {"no", "not", "never", "nope", "nah", "don't", "dont", "didn't", "didnt", "haven't", "havent",
              "hasn't", "hasnt", "wasn't", "wasnt", "weren't", "werent", "isn't", "isnt", "can't", "cant",
              "won't", "wont", "doesn't", "doesnt", "nothing", "none"}
_STOP_WORDS = {"a", "an", "the", "i", "i'm", "im", "me", "my", "it", "it's", "its", "to", "of", "and", "or", "but",
               "so", "is", "am", "are", "was", "be", "been", "that", "this", "for", "on", "in", "at", "with",
               "you", "your", "we", "they", "he", "she", "do", "did", "have", "has", "had", "just", "really",
               "um", "uh", "well", "oh", "okay", "ok", "yeah", "yes", "please", "would", "could", "can", "will",
               "about", "there", "then", "than", "if", "as", "by", "up", "out"}
_NEGATION_TOKEN = "<not>"

_SAYS_NO = re.compile(r"\b(no|nope|nah|not|never|didn't|didnt|did not|don't|dont|do not|haven't|havent|have not|"
                      r"hasn't|wasn't|wasnt|was not|weren't|had no idea|no idea|not really|not yet)\b")
_SAYS_YES = re.compile(r"\b(yes|yeah|yep|yup|sure|of course|definitely|absolutely|correct|right|i did|i do|"
                       r"i have|i knew|knew|i know|aware|already|please do|go ahead|that would be (great|good|nice)|"
                       r"sounds good)\b")
_WAS_DONE = re.compile(r"\b(already (had|have|did|done|got|went|completed)|had it done|got it done|did it|done it|"
                       r"was done|have had|i had (it|the|my|that)|went (in|to) (for|the|my)|completed|took care of it|"
                       r"took the test|got the test|had the (test|exam|screening|visit)|been done)\b")
_NOT_DONE = re.compile(r"\b(haven't|havent|have not|hasn't|not yet|didn't|didnt|did not|never|not done|"
                       r"no,? i (haven't|didn't|have not)|haven't (had|done|gotten|got))\b")


def _normalize(text: str) -> str:
    return (text or "").lower().replace("’", "'").replace("‘", "'")


def meaningful_words(text: str) -> set[str]:
    """The words that carry meaning (no filler words; every kind of 'no' counts as one idea)."""
    words = re.findall(r"[a-z0-9']+", _normalize(text))
    tokens = set()
    for word in words:
        if word in _NEGATIONS:
            tokens.add(_NEGATION_TOKEN)               # "no", "don't", "haven't" all count as the same idea
        elif word not in _STOP_WORDS:
            tokens.add(_stem(word))
    return tokens


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", _normalize(text)))


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


class Evidence:
    """Reads the patient's lines from the live transcript (the transcript keeps growing during the call)."""

    def __init__(self, transcript: Callable[[], list[TranscriptEntry]]) -> None:
        self._transcript = transcript

    def patient_lines(self) -> list[str]:
        return [entry.text for entry in self._transcript() if entry.speaker == Speaker.PATIENT]

    def find(self, quote: str) -> str | None:
        """The patient line (or two consecutive lines) that backs up `quote`, or None if they never said it."""
        wanted = meaningful_words(quote)
        lines = self.patient_lines()
        if not wanted:
            # A short answer with no meaningful words ("yes", "yes please", "no"): it must be the patient's
            # LATEST line, i.e. the answer to the question just asked, never a "yes" given to something earlier.
            said = _plain(quote)
            return lines[-1] if said and lines and said in _plain(lines[-1]) else None
        candidates = list(reversed(lines)) + [f"{a} {b}" for a, b in zip(lines, lines[1:])]
        for line in candidates:
            if len(wanted & meaningful_words(line)) / len(wanted) >= QUOTE_MATCH:
                return line
        return None

    def latest_patient_line(self) -> str:
        lines = self.patient_lines()
        return lines[-1] if lines else ""

    def question_before(self, quote: str) -> str:
        """The question the agent asked right before the patient line that contains `quote` ('' if none)."""
        said = self.find(quote)
        entries = self._transcript()
        for index in range(len(entries) - 1, -1, -1):
            entry = entries[index]
            if entry.speaker == Speaker.PATIENT and said and (entry.text in said or said in entry.text):
                for earlier in reversed(entries[:index]):
                    if earlier.speaker == Speaker.AGENT:
                        return _last_question(earlier.text)
                return ""
        return ""


def pending_question(transcript: list[TranscriptEntry]) -> str:
    """The question the agent was waiting on when the patient's latest line came in (a sentence ending in '?'),
    so the code can step in about something else and then ask it again. '' if there was none."""
    seen_patient = False
    for entry in reversed(transcript):
        if entry.speaker == Speaker.PATIENT:
            seen_patient = True
        elif entry.speaker == Speaker.AGENT and seen_patient:
            question = _last_question(entry.text)
            return question if question.endswith("?") else ""
    return ""


def _last_question(text: str) -> str:
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if part]
    questions = [sentence for sentence in sentences if sentence.endswith("?")]
    return questions[-1] if questions else (sentences[-1] if sentences else "")


def yes_or_no(text: str) -> str:
    """'Yeah, I knew it was due' -> yes; 'No, I didn't know' -> no; otherwise unclear.
    If both appear, the one said first wins ('No... well yes' is rare; 'Yes, but I haven't...' is common)."""
    lowered = _normalize(text)
    no, yes = _SAYS_NO.search(lowered), _SAYS_YES.search(lowered)
    if no and yes:
        return "yes" if yes.start() < no.start() else "no"
    return "yes" if yes else "no" if no else "unclear"


def claims_done(text: str) -> bool:
    """True only if the patient says it WAS done, and nothing in the same words says it wasn't."""
    lowered = _normalize(text)
    return bool(_WAS_DONE.search(lowered)) and not _NOT_DONE.search(lowered)
