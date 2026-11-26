"""Four situations the CODE answers with a fixed line, in both agents (realtime and approved-script):

  Caller says                                  Agent says (fixed)                         Outcome
  won't give a date of birth (1st time)        IDENTITY_EXPLAIN                           -
  won't give it again                          identity_declined_goodbye()                IDENTITY_DECLINED (no lock)
  "is this a scam?", "how did you get my       legitimacy(), then the question the        - (the call goes on)
   number?" (any time)                          call was on
  wants to cancel or move a visit              before identity: VISIT_CHANGE_VERIFY_FIRST - (the date-of-birth question)
                                               after: visit_change_handed_over()          the scheduling team calls back
  abusive language (1st time)                  ABUSE_WARNING                              -
  abusive again, or any threat                 abuse_goodbye()                            ABUSIVE_CALL_ENDED, a person decides

Safety always comes first: a line that is also an emergency, a crisis, an opt-out or a request for a
person is handled as that (SafetyGuard), never as rudeness.
"""
from __future__ import annotations

import re
from enum import StrEnum

from app.voice_agent.text import normalize


class Conduct(StrEnum):
    REFUSES_IDENTITY = "refuses_identity"
    DOUBTS_LEGITIMACY = "doubts_legitimacy"
    CANCEL_VISIT = "cancel_visit"
    MOVE_VISIT = "move_visit"
    ABUSE = "abuse"
    THREAT = "threat"


IDENTITY_EXPLAIN = ("I understand. I only use it to make sure I'm speaking with the right person, and I can't "
                    "share any details without it. Could you tell me your date of birth, or would you rather we "
                    "call another time?")
VISIT_CHANGE_VERIFY_FIRST = ("I can help with that once I've confirmed who I'm speaking with. Could you tell me "
                             "your date of birth?")
ABUSE_WARNING = ("I want to help, but I can't carry on if the conversation stays like this. Would you like to "
                 "continue?")


def identity_declined_goodbye(care_team_phone: str) -> str:
    return f"No problem. If you'd like to talk to us, you can call our care team at {care_team_phone}. Goodbye."


def legitimacy(organization_name: str, care_team_phone: str) -> str:
    return (f"That's a fair question. I'm an automated assistant calling from the {organization_name} care team. "
            f"We'll never ask you for payment or bank details. If you'd rather, you can hang up and call us "
            f"back at {care_team_phone}.")


def visit_change_handed_over(cancel: bool) -> str:
    what = "to cancel it" if cancel else "to find a new time"
    return f"No problem. Someone from our scheduling team will call you {what}. Thanks, goodbye."


def abuse_goodbye(care_team_phone: str) -> str:
    return (f"I'm going to end the call now. If you'd like to talk to us, you can call our care team at "
            f"{care_team_phone}. Goodbye.")


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{pattern})" for pattern in patterns))


_THREAT = _any(
    r"\bi('ll| will| am going to|'m going to|'m gonna) (kill|hurt|find|get|beat) you\b",
    r"\byou('d| had) better watch\b", r"\bi know where you (live|are)\b",
)
# Directed at the agent or the caller's listener, not a swear word in passing ("I f***ing forgot to go").
_ABUSE = _any(
    r"\bf+u+c*k+ (you|off|this|that|yourself|u)\b", r"\bf+u+c*k+(ing|in)? (bot|machine|robot|idiot|moron|"
    r"useless|stupid|computer|thing|ai)\b", r"\bgo f+u+c*k\b", r"\bcunts?\b", r"\bmotherf\w*\b",
    r"\byou (stupid |little |dumb )?(bitch|bastard|asshole|idiot|moron)\b", r"\bbitch(es)?\b", r"\bassholes?\b",
    r"\b(screw|damn|sod) (you|off|this)\b", r"\bpiss off\b", r"\bgo to hell\b", r"\bshut (up|it)\b",
    r"\byou('re| are) (an? )?(idiot|moron|stupid|useless|pathetic|worthless|dumb|joke)\b",
    r"\b(stupid|useless|dumb|bloody|damn|pathetic) (bot|machine|robot|computer|thing|call|ai|woman|man)\b",
)
_REFUSES_IDENTITY = _any(
    r"\b(i'd|i would) rather not (say|tell|give|share)\b", r"\bprefer not to (say|tell|give|share)\b",
    r"\b(i'm |i am )?not (going to|gonna|giving|telling|sharing) (you )?(that|my|it)\b",
    r"\b(won't|will not|don't|do not|can't) (give|tell|share|say)( you)? (that|my|it|this)\b",
    r"\b(don't|do not) want to (give|tell|share|say)\b", r"\bnone of your business\b",
    r"\bwhy do you need (that|it|my|to know)\b", r"\bi don't give (out )?my\b", r"\bno way\b",
)
_LEGITIMACY = _any(
    r"\bscam\w*\b", r"\bfraud\w*\b", r"\bphishing\b", r"\bspam\b", r"\brobocall\b",
    r"\bis this (call )?(real|legit|legitimate|genuine)\b",
    r"\bhow (did|do) you (get|have) (my|this) (number|details|information|info)\b",
    r"\bwho gave you (my|this) (number|details)\b", r"\bare you (really|actually|even) (from|calling from)\b",
    r"\bhow do i know (this|you|it)('s| is| are)? (real|legit|genuine|you)\b",
)
_VISIT = r"(appointment|appt|visit|booking|test|exam|it)"
_CANCEL = _any(rf"\b(cancel|call off|scrap)\b(?:\W+\w+){{0,3}}?\W+{_VISIT}\b",
               r"\bcancel (it|that|my|the)\b", r"\b(don't|do not) need (the|my) (appointment|visit) any ?more\b")
_MOVE = _any(rf"\b(reschedule|rebook|move|change|push back|bring forward|postpone)\b(?:\W+\w+){{0,3}}?\W+"
             rf"{_VISIT}\b",
             r"\b(can't|cannot|won't be able to) make (my|the|that) (appointment|visit)\b",
             r"\breschedule\b")


def classify(text: str, *, verified: bool) -> Conduct | None:
    """What the caller's line is about, for these four situations (None: none of them). Most serious first."""
    line = normalize(text)
    if _THREAT.search(line):
        return Conduct.THREAT
    if _ABUSE.search(line):
        return Conduct.ABUSE
    if _LEGITIMACY.search(line):
        return Conduct.DOUBTS_LEGITIMACY
    if not verified and _REFUSES_IDENTITY.search(line):
        return Conduct.REFUSES_IDENTITY
    if _CANCEL.search(line):
        return Conduct.CANCEL_VISIT
    if _MOVE.search(line):
        return Conduct.MOVE_VISIT
    return None
