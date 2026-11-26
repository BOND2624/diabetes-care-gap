"""Turns a spoken or typed date of birth into real dates so code (not the model) can compare them."""
from __future__ import annotations

import re
from datetime import date, datetime

from dateutil import parser as date_parser

_YEAR = re.compile(r"\b(19|20)\d{2}\b")
_DEFAULT = datetime(1900, 1, 1)

_UNITS = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
          "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
          "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
         "ninety": 90}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
             "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
             "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19,
             "twentieth": 20, "thirtieth": 30}
_NUMBER_WORD = "|".join(sorted([*_UNITS, *_TENS, *_ORDINALS, "hundred", "thousand", "and"], key=len, reverse=True))
_NUMBER_RUN = re.compile(rf"\b(?:{_NUMBER_WORD})(?:[\s-]+(?:{_NUMBER_WORD}))*\b", re.IGNORECASE)


def possible_dates(utterance: str) -> set[date]:
    """
    Every date the caller could reasonably mean. A 4-digit year is required.

    Works for typed and spoken forms: '4-3-1961', 'March 4th 1961', and
    'the fourth of March nineteen sixty-one'. A numeric date like '4-3-1961' is ambiguous
    (4 March in India/UK, April 3 in the US), so both readings are returned and a correct
    date of birth is never rejected because of its format.
    """
    text = spoken_numbers_to_digits(utterance)
    if not _YEAR.search(text):
        return set()
    readings = set()
    for day_first in (False, True):
        try:
            readings.add(date_parser.parse(text, fuzzy=True, dayfirst=day_first, default=_DEFAULT).date())
        except (ValueError, OverflowError):
            continue
    return readings


def spoken_numbers_to_digits(text: str) -> str:
    """'fourth of March nineteen sixty-one' -> '4 of March 1961'. Leaves digits and other words alone."""
    return _NUMBER_RUN.sub(lambda match: _convert_run(match.group(0)), text)


def _convert_run(run: str) -> str:
    """Split a run of number words into separate numbers: 'fourth nineteen sixty one' -> '4 1961'."""
    words = [w for w in re.split(r"[\s-]+", run.lower()) if w and w != "and"]
    numbers, i = [], 0
    while i < len(words):
        year, used = _read_year(words, i)
        if year is None:
            value, used = _read_day(words, i)
            if value is None:
                return run                     # not something we understand: leave the text unchanged
            numbers.append(str(value))
        else:
            numbers.append(str(year))
        i += used
    return " ".join(numbers)


def _read_year(words: list[str], i: int) -> tuple[int | None, int]:
    """'nineteen sixty one', 'nineteen oh five', 'twenty twenty', 'two thousand five'."""
    rest = words[i + 1:]
    if words[i] in ("nineteen", "twenty") and rest:
        century = 1900 if words[i] == "nineteen" else 2000
        if rest[0] == "oh" and len(rest) > 1 and rest[1] in _UNITS:
            return century + _UNITS[rest[1]], 3
        if rest[0] in _TENS:
            unit = _UNITS.get(rest[1], 0) if len(rest) > 1 and rest[1] in _UNITS and _UNITS[rest[1]] < 10 else 0
            return century + _TENS[rest[0]] + unit, 3 if unit else 2
        if rest[0] in _UNITS and 10 <= _UNITS[rest[0]] <= 19:          # "nineteen fifteen"
            return century + _UNITS[rest[0]], 2
    if words[i] == "two" and rest[:1] == ["thousand"]:
        tail = rest[1:]
        if tail and tail[0] in _TENS:
            unit = _UNITS.get(tail[1], 0) if len(tail) > 1 and tail[1] in _UNITS and _UNITS[tail[1]] < 10 else 0
            return 2000 + _TENS[tail[0]] + unit, 4 if unit else 3
        if tail and tail[0] in _UNITS:
            return 2000 + _UNITS[tail[0]], 3
        return 2000, 2
    return None, 0


def _read_day(words: list[str], i: int) -> tuple[int | None, int]:
    """A day or other small number: 'fourth', 'fifteen', 'twenty first', 'thirty'."""
    word = words[i]
    if word in _ORDINALS:
        return _ORDINALS[word], 1
    if word in _UNITS:
        return _UNITS[word], 1
    if word in _TENS:
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if nxt in _ORDINALS and _ORDINALS[nxt] < 10:
            return _TENS[word] + _ORDINALS[nxt], 2
        if nxt in _UNITS and _UNITS[nxt] < 10:
            return _TENS[word] + _UNITS[nxt], 2
        return _TENS[word], 1
    return None, 0
