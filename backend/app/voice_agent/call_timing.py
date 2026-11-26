"""
Time rules for outreach calls (all datetimes are timezone-aware).

No policy numbers live here. Every hour comes from the campaign (calling hours, callback hours, retry gap,
redial gap: CampaignSettings) or the clinic (what "morning" means, the default callback time:
data/clinic.json). This module only has the language rules for reading "tomorrow at 5 pm".

  align_to_window     the earliest time >= moment inside a daily window (optionally weekdays only)
  align_to_hours      the same, for a CallingHours (calling hours or callback hours)
  retry_time          next automatic attempt, at a DIFFERENT part of the day (or the patient's preference)
  parse_callback_text "tomorrow at 5 pm", "day after tomorrow", "three days from now" -> datetime
  resolve_callback    the patient's request -> the time asked for, whether it is inside callback hours,
                      and (if not) the nearest times we CAN call, for the agent to offer
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, tzinfo

from app.voice_agent.clinic import WEEKDAY_NAMES, ClinicConfig
from app.voice_agent.domain import HOURS_IN_DAY, CallingHours, is_weekend
from app.voice_agent.zones import as_zone

# ---- language rules (how people say times), not clinic policy
_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "a couple of": 2, "couple of": 2, "a few": 3, "few": 3}
_AMOUNT = r"(\d+|a couple of|couple of|a few|few|an?|one|two|three|four|five|six|seven)"
_UNIT = r"(minute|min|hour|hr|day|week)s?"
# "in 3 days", "in a couple of days", "3 days from now", "three days later", "after 2 days"
_RELATIVE = [re.compile(rf"\bin\s+{_AMOUNT}\s*{_UNIT}\b"),
             re.compile(rf"\b{_AMOUNT}\s*{_UNIT}\s+(?:from\s+(?:now|today)|later|after\s+today)\b"),
             re.compile(rf"\bafter\s+{_AMOUNT}\s*{_UNIT}\b"),
             re.compile(r"(?<![\w:])(?:\d+|a couple of|couple of|a few|one|two|three|four|five|six|seven)\s*"
                        r"(day|week)s?\b(?!\s+ago)")]   # bare "three days in the evening"
_DAY_AFTER_TOMORROW = re.compile(r"\b(day\s+after\s+tomorrow|overmorrow|parso|parson)\b")
_DAYS_IN_WEEK = 7
_MAX_DAYS_TO_SEARCH = 31          # safety stop for the "next allowed moment" search (a window always exists)
# On a clinic call a bare "at 6" / "after 7" means the evening, not 6 or 7 in the morning.
_BARE_HOURS_MEANING_PM = range(1, 8)


def at(moment: datetime, hour: int, minute: int = 0) -> datetime:
    return moment.replace(hour=hour, minute=minute, second=0, microsecond=0)


def at_time(moment: datetime, clock: time) -> datetime:
    return at(moment, clock.hour, clock.minute)


def align_to_window(moment: datetime, start_hour: int, end_hour: int, skip_weekends: bool = True) -> datetime:
    """The earliest time >= moment that is inside the daily window on an allowed day."""
    for _ in range(_MAX_DAYS_TO_SEARCH):
        if skip_weekends and is_weekend(moment):
            moment = at(moment + timedelta(days=1), start_hour)
        elif moment.hour < start_hour:
            moment = at(moment, start_hour)
        elif moment.hour >= end_hour:
            moment = at(moment + timedelta(days=1), start_hour)
        else:
            return moment
    return moment


def align_to_hours(moment: datetime, hours: CallingHours) -> datetime:
    return align_to_window(moment.astimezone(as_zone(hours.timezone)), hours.start_hour, hours.end_hour,
                           hours.skip_weekends)


def retry_time(now: datetime, *, start_hour: int, end_hour: int, skip_weekends: bool, gap_hours: int,
               redial_after_hours: int, tried_hours: Iterable[int], preferred: str | None, clinic: ClinicConfig,
               same_day_ok: bool = False) -> datetime:
    """
    A dropped call (same_day_ok): again after `redial_after_hours`, if that is still today.
    Otherwise after the retry gap, in a part of the day NOT tried yet (or the patient's preferred part).
    Never sooner than the gap: with a short gap the retry can be later the same day; with a gap of a day
    or more it is always on a later day.
    """
    if same_day_ok:
        candidate = align_to_window(now + timedelta(hours=redial_after_hours), start_hour, end_hour, skip_weekends)
        if candidate.date() == now.date():
            return candidate
    if preferred in clinic.day_part_names:
        clock = clinic.preferred_time(preferred)
    else:
        tried = {clinic.day_part_of(time(hour)) for hour in tried_hours}
        part = next((name for name in clinic.day_part_names if name not in tried), clinic.day_part_names[0])
        clock = clinic.preferred_time(part)
    hour = min(max(clock.hour, start_hour), end_hour - 1)          # keep it inside calling hours
    minute = clock.minute if hour == clock.hour else 0
    earliest = now + timedelta(hours=gap_hours)
    candidate = align_to_window(at(earliest, hour, minute), start_hour, end_hour, skip_weekends)
    if gap_hours < HOURS_IN_DAY and candidate < earliest:          # that time of day has already passed: next day
        candidate = align_to_window(at(earliest + timedelta(days=1), hour, minute), start_hour, end_hour,
                                    skip_weekends)
    return candidate


# ---------------------------------------------------------------------------- callbacks
@dataclass(frozen=True)
class CallbackResolution:
    requested: datetime                  # the time the patient asked for (or the default, if they gave none)
    resolved_by: str                     # "parsed_text" | "agent_iso" | "default_next_day"
    allowed: bool                        # inside callback hours?
    alternatives: list[datetime] = field(default_factory=list)   # nearest times we CAN call, if not allowed


def resolve_callback(now: datetime, preferred_time: str, iso_guess: str | None, *, hours: CallingHours,
                     clinic: ClinicConfig) -> CallbackResolution:
    """
    Turn the patient's request into a concrete time, and check it against the callback hours.

    The patient's own words are read by CODE first ("tomorrow", "Friday", "in 3 days", "after 6"), because the
    model's date arithmetic can be wrong (it once put "tomorrow at 5 pm" on the same day). The model's ISO guess
    is only used when the words alone don't give a time. Nothing is moved silently: if the time is outside
    callback hours, `allowed` is False and the agent offers the alternatives to the patient.
    """
    horizon = now + timedelta(days=clinic.max_callback_days_ahead)
    moment, how = parse_callback_text(now, preferred_time, clinic), "parsed_text"
    if moment is None or moment <= now:
        moment, how = _parse_iso(iso_guess, now.tzinfo), "agent_iso"
    if moment is None or moment <= now or moment > horizon:
        # No usable time: the clinic's default time tomorrow, moved into callback hours. Nothing to negotiate.
        default = align_to_hours(at_time(now + timedelta(days=1), clinic.default_callback_time), hours)
        return CallbackResolution(default, "default_next_day", True)
    if hours.allows(moment):
        return CallbackResolution(moment, how, True)
    return CallbackResolution(moment, how, False, _nearest_allowed(now, moment, hours))


def _nearest_allowed(now: datetime, requested: datetime, hours: CallingHours) -> list[datetime]:
    """Up to two offers: the last hour we call on the requested day (if it hasn't passed), and the first
    allowed time after the requested one."""
    local = requested.astimezone(as_zone(hours.timezone))
    options = []
    day_allowed = not (hours.skip_weekends and is_weekend(local))
    if day_allowed and local.hour >= hours.end_hour:
        options.append(at(local, hours.end_hour - 1))           # e.g. asked 21:00 -> offer 19:00 that day
    options.append(align_to_hours(local, hours))                  # e.g. asked 21:00 -> offer 08:00 next day
    return sorted({moment for moment in options if moment > now})


def parse_callback_text(now: datetime, text: str, clinic: ClinicConfig) -> datetime | None:
    """'tomorrow at 5 pm', 'in 3 days evening', 'Friday morning', 'after 6' -> datetime (in now's timezone)."""
    lowered = " ".join((text or "").lower().replace("-", " ").split())
    clock = _clock_time(lowered, clinic)
    relative = next((m for pattern in _RELATIVE if (m := pattern.search(lowered))), None)
    if relative:
        if relative.re is _RELATIVE[-1]:           # bare form: the number is not a captured group
            number = re.match(r"(\d+|a couple of|couple of|a few|one|two|three|four|five|six|seven)",
                              relative.group(0)).group(1)
            amount, unit = (int(number) if number.isdigit() else _NUMBER_WORDS[number]), relative.group(1)
        else:
            amount = int(relative.group(1)) if relative.group(1).isdigit() else _NUMBER_WORDS[relative.group(1)]
            unit = relative.group(2)
        if unit.startswith("min"):
            return now + timedelta(minutes=amount)
        if unit.startswith("h"):
            return now + timedelta(hours=amount)
        base = now + timedelta(days=amount * (_DAYS_IN_WEEK if unit == "week" else 1))
        return at_time(base, clock or clinic.default_callback_time)

    base = None
    if _DAY_AFTER_TOMORROW.search(lowered):              # check BEFORE "tomorrow": it contains the word
        base = now + timedelta(days=2)
    elif "tomorrow" in lowered:
        base = now + timedelta(days=1)
    elif "next week" in lowered:
        base = now + timedelta(days=_DAYS_IN_WEEK)
    elif "weekend" in lowered:
        saturday = WEEKDAY_NAMES.index("saturday")
        base = now + timedelta(days=(saturday - now.weekday()) % _DAYS_IN_WEEK or _DAYS_IN_WEEK)
    else:
        for index, weekday in enumerate(WEEKDAY_NAMES):
            if weekday in lowered:
                base = now + timedelta(days=(index - now.weekday()) % _DAYS_IN_WEEK or _DAYS_IN_WEEK)
                break
    if base is None and re.search(r"\b(today|tonight|later|this (morning|afternoon|evening))\b", lowered):
        base = now
    if base is None and clock:
        candidate = at_time(now, clock)
        base = now if candidate > now else now + timedelta(days=1)
    if base is None:
        return None
    return at_time(base, clock or clinic.default_callback_time)


def _clock_time(text: str, clinic: ClinicConfig) -> time | None:
    match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", text)
    if match:
        hour, minute, period = int(match.group(1)), int(match.group(2) or 0), match.group(3)[0]
        return time((hour % 12) + (12 if period == "p" else 0), minute)
    match = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if match:
        return time(int(match.group(1)), int(match.group(2)))
    match = re.search(r"\b(?:after|around|at|by|before)\s+(\d{1,2})\b(?!\s*(?:minute|min|hour|hr|day|week))", text)
    if match:
        hour = int(match.group(1))
        if hour <= 23:
            return time(hour + 12 if hour in _BARE_HOURS_MEANING_PM else hour)
    return next((clock for word, clock in clinic.spoken_times().items() if re.search(rf"\b{word}\b", text)), None)


def _parse_iso(value: str | None, zone: tzinfo) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=zone) if parsed.tzinfo is None else parsed.astimezone(zone)
