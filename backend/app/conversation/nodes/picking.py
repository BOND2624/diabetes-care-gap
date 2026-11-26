"""Which of the offered days or times the patient chose, from what they said (or clicked).

Plain code, no model: the choice decides what is booked, so it must be exact. A button sends its
own words ("21 November", "2:00 PM"); typed answers like "the 22nd", "Friday", "the second one",
"2pm" or "14:00" work too. Anything that does not point at exactly one offer returns None and
the agent asks again.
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
    for number in numbers:
        found = [
            i for i, day in enumerate(days) if day.day == number and month in (None, day.month)
        ]
        if len(found) == 1:
            return found[0]
    weekday = [i for i, day in enumerate(days) if WEEKDAYS[day.weekday()] in words]
    if len(weekday) == 1:
        return weekday[0]
    if month is not None:
        in_month = [i for i, day in enumerate(days) if day.month == month]
        if len(in_month) == 1 and not numbers:
            return in_month[0]
    return _ordinal(lowered, len(days))


def _as_time(moment: datetime | time) -> time:
    return moment.time() if isinstance(moment, datetime) else moment


def pick_time(text: str, times: list[datetime] | list[time]) -> int | None:
    """Index of the chosen time among `times`, or None. '2', '2pm', '2:00 PM' and '14:00' all
    find 14:00 when it is offered; a bare '2' finds 2 AM only if that is what is offered."""
    offered = [_as_time(moment) for moment in times]
    for match in CLOCK.finditer(text):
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
    return _ordinal(text, len(offered))
