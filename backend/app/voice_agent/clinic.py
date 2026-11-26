"""
Clinic rules that are the same for every campaign, loaded from data/clinic.json.

  day_parts         what "morning", "afternoon" and "evening" mean: when each starts, and the time we use
                    when a patient says just "in the evening" (also used to spread retries over the day)
  time_words        other spoken times: "noon", "tonight"
  callbacks         the time used when a patient names a day but no time; how far ahead a callback may be
  care_items        approved wording for "what does the test involve?" (non-diagnostic)
  identity          how many wrong dates of birth are allowed
  appointments      slot times, opening hours, open days, locations, minimum notice, options offered per call
  scenario_clock    the fixed "now" of scenario runs (matches the dates in appointment_slots.json)

Per-campaign rules (calling hours, callback hours, retry gap, ...) live in CampaignSettings instead.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path

from app.voice_agent.domain import CareGap

WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


@dataclass(frozen=True)
class DayPart:
    name: str
    starts: time          # this part of the day begins here (and runs until the next one begins)
    preferred: time       # the time we use for "in the <name>"


@dataclass(frozen=True)
class ClinicConfig:
    day_parts: tuple[DayPart, ...]              # in order through the day
    time_words: dict[str, time]
    default_callback_time: time
    max_callback_days_ahead: int
    slot_times: tuple[time, ...]
    opens_at: time                              # only slots inside opening hours ON THE PATIENT'S CLOCK are offered
    closes_at: time
    open_weekdays: frozenset[int]               # 0 = Monday
    min_lead_hours: int
    options_per_offer: int
    slot_days_after_campaign: int
    locations: dict[CareGap, str]
    scenario_clock: datetime
    max_dob_attempts: int                       # wrong dates of birth allowed before the call is ended
    care_item_info: dict[CareGap, str]          # approved wording for "what does the test involve?"

    # ---- day parts
    @property
    def day_part_names(self) -> list[str]:
        return [part.name for part in self.day_parts]

    def day_part_of(self, moment: time) -> str:
        """The part of the day a time falls in: 09:00 -> 'morning', 17:00 -> 'evening'."""
        current = self.day_parts[0].name
        for part in self.day_parts:
            if moment >= part.starts:
                current = part.name
        return current

    def preferred_time(self, day_part: str) -> time:
        return next(part.preferred for part in self.day_parts if part.name == day_part)

    def day_part_in(self, text: str | None) -> str | None:
        """'mornings are best' -> 'morning'."""
        lowered = (text or "").lower()
        return next((name for name in self.day_part_names if name in lowered), None)

    def spoken_times(self) -> dict[str, time]:
        """Every word that names a time of day: the day parts and the extra words."""
        return {**{part.name: part.preferred for part in self.day_parts}, **self.time_words}

    def is_afternoon_or_later(self, moment: time) -> bool:
        return self.day_part_of(moment) != self.day_parts[0].name


def _clock(value: str) -> time:
    return time.fromisoformat(value)


def load_clinic(path: Path) -> ClinicConfig:
    raw = json.loads(path.read_text(encoding="utf-8"))
    parts = tuple(sorted((DayPart(p["name"], _clock(p["starts"]), _clock(p["preferred"])) for p in raw["day_parts"]),
                         key=lambda part: part.starts))
    appointments, callbacks = raw["appointments"], raw["callbacks"]
    return ClinicConfig(
        day_parts=parts,
        time_words={word: _clock(value) for word, value in raw.get("time_words", {}).items()},
        default_callback_time=_clock(callbacks["default_time"]),
        max_callback_days_ahead=int(callbacks["max_days_ahead"]),
        slot_times=tuple(_clock(t) for t in appointments["slot_times"]),
        opens_at=_clock(appointments["opening_hours"]["from"]),
        closes_at=_clock(appointments["opening_hours"]["to"]),
        open_weekdays=frozenset(WEEKDAY_NAMES.index(day.lower()) for day in appointments["open_weekdays"]),
        min_lead_hours=int(appointments["min_lead_hours"]),
        options_per_offer=int(appointments["options_per_offer"]),
        slot_days_after_campaign=int(appointments["days_after_campaign"]),
        locations={CareGap(gap): place for gap, place in appointments["locations"].items()},
        scenario_clock=datetime.fromisoformat(raw["scenario_clock"]),
        max_dob_attempts=int(raw["identity"]["max_date_of_birth_attempts"]),
        care_item_info={CareGap(key): value for key, value in raw.get("care_items", {}).items()
                        if not key.startswith("_")},
    )
