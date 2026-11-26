"""The greeting gate: what the person who answers says BEFORE their identity is confirmed.

Before the date of birth is checked, the call must never be pushed: a busy patient is asked once
when to call back, a voicemail gets no message (privacy), someone else gets a polite goodbye.
Both agents (realtime and approved-script) use this module, so the same words always lead to the
same outcome and the same fixed line:

  Caller says (not yet verified)              Agent says (fixed)                         Outcome
  a voicemail greeting (first line only)      nothing: hang up, no message               MACHINE_DETECTED_NO_MESSAGE
  "wrong number", "no one by that name"       WRONG_NUMBER_GOODBYE                       WRONG_NUMBER
  not the patient / not there (first line)    NOT_THE_PATIENT_GOODBYE                    THIRD_PARTY_NO_CONTACT
  busy WITH a time ("call me Monday at 2")    callback_goodbye(<time>)                   CALLBACK_SCHEDULED
  busy, no time                               BUSY_ASK_TIME (asked once)                 -
    -> then a time                            callback_goodbye(<time>)                   CALLBACK_SCHEDULED
    -> then "go ahead" / "ok" / "yes"         the date-of-birth question                 -
    -> then anything else                     BUSY_GOODBYE                               BUSY

It NEVER asks a busy caller for a date of birth.
"""
from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum

from app.voice_agent.call_timing import parse_callback_text
from app.voice_agent.clinic import ClinicConfig
from app.voice_agent.text import normalize


class GreetingReply(StrEnum):
    VOICEMAIL = "voicemail"
    WRONG_NUMBER = "wrong_number"
    NOT_THE_PATIENT = "not_the_patient"
    BUSY = "busy"
    GO_AHEAD = "go_ahead"


IDENTITY_QUESTION = "Thanks. To protect your privacy, could you tell me your date of birth?"
BUSY_ASK_TIME ="No problem at all. When would be a better time to call you?"
BUSY_GOODBYE = "No worries, we'll try you again another time. Bye for now."
NOT_THE_PATIENT_GOODBYE = "Okay, no problem. We'll try again another time. Thanks, goodbye."
WRONG_NUMBER_GOODBYE = "Oh, I'm sorry to bother you. Have a good day. Goodbye."
CALLBACK_BY_TEAM = "Okay, someone from our team will call you back around then. Bye for now."


def callback_goodbye(when: str) -> str:
    return f"Okay, we'll call you back on {when}. Bye for now."


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{pattern})" for pattern in patterns))


_VOICEMAIL = _any(
    r"\b(leave|record) (a|your) (message|name)\b", r"\bafter the (tone|beep)\b", r"\byou('ve| have) reached\b",
    r"\b(is )?(not available|unavailable) (right now|at the moment|to take your call)\b", r"\bvoice ?mail\b",
    r"\bmailbox\b", r"\bat the tone\b", r"\bplease leave\b",
)
_WRONG_NUMBER = _any(
    r"\bwrong (number|person)\b", r"\bno ?one (by|with|of|called|named) that name\b",
    r"\bnobody (by|called|named|of) (that|this)\b", r"\b(don't|do not) know (anyone|anybody|any) (by|called|named)\b",
    r"\byou('ve| have) (got )?the wrong\b", r"\bno(body| one) (lives|is) here (by|called|named)\b",
)
_THIRD_PARTY = _any(
    r"\b(she|he|they)('s| is| are) not (here|home|in|around|available)\b",
    r"\b(she|he|they)('s| is| are) (out|away|at work|asleep|sleeping|in hospital|not in)\b",
    r"\b(she|he|they) (isn't|aren't) (here|home|in|around|available)\b",
    r"\bthis is (her|his|their) (husband|wife|son|daughter|mother|mom|mum|father|dad|partner|carer|"
    r"caregiver|brother|sister|friend|neighbou?r)\b",
    r"\bnot me\b", r"\b(i'm|i am) not (him|her|them)\b",
)
_BARE_NO = re.compile(r"^\W*(no|nope|nah)\W*$")
_BUSY = _any(
    r"\b(can't|cannot|won't be able to|unable to|not able to) (talk|speak|chat|do this)\b",
    r"\bnot (a |the )?(good|great|convenient|right) time\b", r"\b(bad|busy) time\b",
    r"\b(i'm|i am) (busy|driving|at work|working|in a meeting|on the other line|with (a )?(customer|patient|"
    r"someone)|in the middle of)\b",
    r"\bcall (me )?(back|later|tomorrow|another time|again|at|on|in|after)\b", r"\bnot (right )?now\b",
    r"\banother time\b", r"\bin a meeting\b", r"\bdriving\b", r"\bbusy\b", r"\bat work\b",
)
_GO_AHEAD = _any(
    r"\bgo ahead\b", r"\bi (have|'ve got|got) (a|one) (minute|moment|sec|second)\b", r"\bmake it (quick|fast)\b",
    r"\bbe quick\b", r"\bi can talk( now)?\b", r"\bnow (is|works) (fine|ok|okay|good)\b",
)
_YES_START = re.compile(r"^\W*(ok|okay|yes|yeah|yep|sure|fine|alright|all right|actually|go on|carry on|"
                        r"speaking|it's me|this is (her|him|me))\b")
_LATER = re.compile(r"\blater\b")


def classify(text: str, *, first_line: bool, asked_for_time: bool) -> GreetingReply | None:
    """How the caller answered at the greeting. None: the normal flow continues ("yes, speaking", a date of
    birth, "who is this?")."""
    line = normalize(text)
    if first_line and _VOICEMAIL.search(line):
        return GreetingReply.VOICEMAIL
    if _WRONG_NUMBER.search(line):
        return GreetingReply.WRONG_NUMBER
    if asked_for_time:
        if _GO_AHEAD.search(line) or _YES_START.search(line):
            return GreetingReply.GO_AHEAD
        return GreetingReply.BUSY
    if first_line and _THIRD_PARTY.search(line):
        return GreetingReply.NOT_THE_PATIENT
    if _BUSY.search(line) and not _GO_AHEAD.search(line):
        return GreetingReply.BUSY
    if first_line and _BARE_NO.search(line):
        return GreetingReply.NOT_THE_PATIENT
    return None


def asked_time(text: str, now: datetime, clinic: ClinicConfig) -> datetime | None:
    """The future time the caller named ("Monday at 2 pm", "tomorrow morning"); "later" alone is not a time."""
    words = _LATER.sub(" ", normalize(text))
    moment = parse_callback_text(now, words, clinic)
    if moment is None or moment <= now:
        return None
    return moment
