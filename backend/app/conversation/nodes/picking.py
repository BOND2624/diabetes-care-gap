"""Which of the offered days or times the patient chose, from what they said (or clicked).

Plain code, no model: the choice decides what is booked, so it must be exact. A button sends its
own words ("21 November", "2:00 PM"); typed or spoken answers like "the 22nd", "Friday", "the
second one", "2pm", "14:00", "three in the afternoon" or "half past two" work too. Anything that
does not point at exactly one offer returns None and the agent asks again.

A sentence that names a day ("Tuesday the third") is never read as a position in a list of times
("the third one"), and a weekday and a date that disagree ("Tuesday the third" when the 3rd is a
Thursday) point at no day, so the patient is asked which they meant.
"""

import re
from datetime import date, datetime, time

MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
            ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
            ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for name in names
}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# No bare number words: "the second one" must not match "one".
ORDINALS = (
    (0, ("first", "1st", "earliest", "soonest")),
    (1, ("second", "2nd")),
    (2, ("third", "3rd")),
    (3, ("fourth", "4th")),
    (-1, ("last", "latest")),
)
# Day-of-month words, for dates only ("the third" is the 3rd).
DAY_WORDS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
    "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13,
    "fourteenth": 14, "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18,
    "nineteenth": 19, "twentieth": 20, "twenty first": 21, "twenty second": 22,
    "twenty third": 23, "twenty fourth": 24, "twenty fifth": 25, "twenty sixth": 26,
    "twenty seventh": 27, "twenty eighth": 28, "twenty ninth": 29, "thirtieth": 30,
    "thirty first": 31,
}
# Spoken clock hours and minutes ("three thirty in the afternoon").
HOUR_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
MINUTE_WORDS = {"fifteen": 15, "thirty": 30, "forty five": 45, "forty-five": 45}
_HOUR = "|".join(HOUR_WORDS) + r"|\d{1,2}"

ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DAY_NUMBER = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\b")
CLOCK = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?(?![\w:])", re.IGNORECASE)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _ordinal(text: str, count: int) -> int | None:
    words = _words(text)
    for index, names in ORDINALS:
        if words & set(names):
            position = index if index >= 0 else count - 1
            return position if 0 <= position < count else None
    return None


def _names_a_day(text: str) -> bool:
    """The sentence is about a date (a weekday, a month, today or tomorrow)."""
    words = _words(text)
    return bool(words & set(WEEKDAYS) or words & set(MONTHS) or words & {"today", "tomorrow"})


def _hour(word: str) -> str:
    return str(HOUR_WORDS.get(word, word))


def spoken_clock(text: str) -> str:
    """Spoken times written as digits, so CLOCK reads them: 'three in the afternoon' -> '3 pm',
    'half past two' -> '2:30', 'eleven thirty' -> '11:30', 'noon' -> '12 pm'."""
    lowered = text.lower().replace("o'clock", " ").replace("o’clock", " ")
    lowered = re.sub(r"\b(noon|midday)\b", "12 pm", lowered)
    lowered = re.sub(rf"\bhalf past ({_HOUR})\b", lambda m: f"{_hour(m[1])}:30", lowered)
    lowered = re.sub(rf"\bquarter past ({_HOUR})\b", lambda m: f"{_hour(m[1])}:15", lowered)
    for words, minute in MINUTE_WORDS.items():
        lowered = re.sub(
            rf"\b({_HOUR})[ -]{words}\b",
            lambda m, minute=minute: f"{_hour(m[1])}:{minute:02d}",
            lowered,
        )
    # A bare "one" is a pronoun ("I'd like one"): a time only as "at one" or "one pm".
    lowered = re.sub(r"\bat one\b", "at 1", lowered)
    lowered = re.sub(r"\bone(?=\s*(?:a\.?m\b|p\.?m\b|in the\b))", "1", lowered)
    hours = "|".join(word for word in HOUR_WORDS if word != "one")
    lowered = re.sub(rf"\b({hours})\b", lambda m: _hour(m[1]), lowered)
    lowered = re.sub(r"\s+in the morning\b", " am", lowered)
    lowered = re.sub(r"\s+(?:in the afternoon|in the evening|at night|tonight)\b", " pm", lowered)
    return lowered


def _day_words(lowered: str) -> list[int]:
    """'the third' as a date (the 3rd). 'The third one' or 'the third option' is a position in
    the list instead, and 'the twenty third' is the 23rd, not the 3rd."""
    found = []
    for name, number in DAY_WORDS.items():
        if not re.search(rf"\bthe {name}\b(?!\s+(?:one|option|day|time)\b)", lowered):
            continue
        if " " not in name and re.search(rf"\b(?:twenty|thirty) {name}\b", lowered):
            continue
        found.append(number)
    return found


def pick_day(text: str, days: list[date]) -> int | None:
    """Index of the chosen day among `days`, or None."""
    lowered = text.lower()
    iso = ISO_DATE.search(lowered)
    if iso:
        wanted = date(int(iso[1]), int(iso[2]), int(iso[3]))
        return days.index(wanted) if wanted in days else None
    words = _words(lowered)
    month = next((MONTHS[word] for word in words if word in MONTHS), None)
    numbers = [int(match) for match in DAY_NUMBER.findall(lowered)]
    numbers += _day_words(lowered)
    named = {WEEKDAYS.index(word) for word in words if word in WEEKDAYS}
    if named and numbers:
        # "Tuesday the third": the weekday and the date must be the same offered day, or the
        # patient is asked which one they meant.
        both = [
            i
            for i, day in enumerate(days)
            if day.day in numbers and day.weekday() in named and month in (None, day.month)
        ]
        return both[0] if len(both) == 1 else None
    for number in numbers:
        found = [
            i for i, day in enumerate(days) if day.day == number and month in (None, day.month)
        ]
        if len(found) == 1:
            return found[0]
    weekday = [i for i, day in enumerate(days) if day.weekday() in named]
    if len(weekday) == 1:
        return weekday[0]
    if month is not None:
        in_month = [i for i, day in enumerate(days) if day.month == month]
        if len(in_month) == 1 and not numbers:
            return in_month[0]
    if numbers:
        return None  # a date that is not offered: never read as "the third one" in the list
    return _ordinal(lowered, len(days))


def day_conflict(text: str, days: list[date]) -> tuple[date, date] | None:
    """'Tuesday the third' when the offered 3rd is a Thursday and a Tuesday is offered too:
    (the dated day, the named weekday), so the agent can ask which one they meant."""
    lowered = text.lower()
    named = {WEEKDAYS.index(word) for word in _words(lowered) if word in WEEKDAYS}
    numbers = [int(match) for match in DAY_NUMBER.findall(lowered)]
    numbers += _day_words(lowered)
    if not named or not numbers:
        return None
    dated = [day for day in days if day.day in numbers]
    by_name = [day for day in days if day.weekday() in named]
    if len(dated) != 1 or dated[0].weekday() in named or not by_name:
        return None
    return dated[0], by_name[0]


def _as_time(moment: datetime | time) -> time:
    return moment.time() if isinstance(moment, datetime) else moment


def pick_time(text: str, times: list[datetime] | list[time]) -> int | None:
    """Index of the chosen time among `times`, or None. '2', '2pm', '2:00 PM', '14:00' and 'two
    in the afternoon' all find 14:00 when it is offered; a bare '2' finds 2 AM only if that is
    what is offered. A list position ('the second one') counts only in a sentence that names no
    day: in 'Tuesday the third' the third is a date, not the third time."""
    offered = [_as_time(moment) for moment in times]
    for match in CLOCK.finditer(spoken_clock(text)):
        hour, minute = int(match[1]), int(match[2] or 0)
        if hour > 23 or minute > 59:
            continue
        meridiem = (match[3] or "").lower().replace(".", "")
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        candidates = [(hour, minute)]
        if not meridiem and hour < 12:
            candidates.append((hour + 12, minute))  # "at 2" on a clinic day means 2 PM too
        for wanted in candidates:
            found = [i for i, at in enumerate(offered) if (at.hour, at.minute) == wanted]
            if len(found) == 1:
                return found[0]
    if _names_a_day(text):
        return None
    return _ordinal(text, len(offered))
