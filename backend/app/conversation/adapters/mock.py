"""Offline providers for automated checks and local work. Deterministic on purpose."""

import json
import re
from datetime import date
from zlib import crc32

from app.ai.prompts import build_extraction_prompt
from app.conversation.adapters.contracts import DateOffer, SlotOffer, TokenUsage, estimate_tokens

CALL_RESULTS = ("connected", "connected", "connected", "no_answer", "busy", "connected")
DATE_PATTERNS = (
    re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b"),
    re.compile(r"\b(?P<month>\d{1,2})/(?P<day>\d{1,2})/(?P<year>\d{4})\b"),
)
ZIP_PATTERN = re.compile(r"(?<![\d/-])\d{5}(?![\d/-])")
SELECTION_PHRASES = (
    ("0", ("first", "1")),
    ("1", ("second", "2")),
    ("2", ("third", "3")),
)
INTENT_PHRASES = (
    ("wrong_person", ("wrong number", "no one by that name")),
    ("third_party", ("not here", "not home", "isn't here")),
    ("already_done", ("already had", "already done", "had it done")),
    # Not now / does not want to talk: checked before "no", so "no, I can't talk now" is a callback.
    (
        "later",
        (
            "later", "not now", "busy", "bad time", "not a good time", "another time",
            "call me back", "call back", "can't talk", "cannot talk", "can not talk",
            "don't want to talk", "do not want to talk", "dont want to talk", "not talk now",
        ),
    ),
    ("no", ("no", "not interested", "nope")),
    ("yes", ("yes", "yeah", "yep", "yup", "sure", "okay", "correct", "that's right")),
)
BARRIER_PHRASES = (
    ("transportation", ("ride", "transport", "bus", "car", "get there")),
    ("cost", ("cost", "copay", "afford", "expensive", "deductible")),
    ("scheduling", ("work", "shift", "schedule", "time off")),
    ("medication_access", ("pharmacy", "refill", "prescription")),
    ("health_literacy", ("don't understand", "confusing")),
    ("language", ("language", "interpreter", "english")),
)


def _contains_word(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def _first_match(text: str, table: tuple[tuple[str, tuple[str, ...]], ...]) -> str | None:
    for value, phrases in table:
        if any(_contains_word(text, phrase) for phrase in phrases):
            return value
    return None


class MockDialer:
    def start_call(self, outreach_job_id: str) -> str:
        return CALL_RESULTS[crc32(outreach_job_id.encode()) % len(CALL_RESULTS)]


class MockModelClient:
    """Keyword stand-in for the LLM. Same schemas, no network.

    Usage is counted on the same prompt and answer the real model would see, but the count is an
    estimate (no tokenizer runs here), so every request is marked estimated.
    """

    def __init__(self) -> None:
        self.usage = TokenUsage()

    def extract(self, utterance: str, schema_name: str) -> dict[str, str]:
        answer = self._answer(utterance.lower(), schema_name)
        prompt = f"{build_extraction_prompt(schema_name)}\n\n{utterance}"
        self.usage.add(estimate_tokens(prompt), estimate_tokens(json.dumps(answer)), estimated=True)
        return answer

    def _answer(self, text: str, schema_name: str) -> dict[str, str]:
        if schema_name == "verification":
            return self._extract_verification(text)
        if schema_name == "intent":
            return {"intent": _first_match(text, INTENT_PHRASES) or "unclear"}
        if schema_name == "barrier":
            return {"barrier": _first_match(text, BARRIER_PHRASES) or "none"}
        if schema_name == "selection":
            return {"selection": _first_match(text, SELECTION_PHRASES) or ""}
        raise ValueError(f"Unknown schema: {schema_name}")

    @staticmethod
    def _extract_verification(text: str) -> dict[str, str]:
        found: dict[str, str] = {}
        for pattern in DATE_PATTERNS:
            match = pattern.search(text)
            if match:
                year, month, day = match["year"], match["month"], match["day"]
                found["date_of_birth"] = f"{year}-{int(month):02d}-{int(day):02d}"
                break
        zip_match = ZIP_PATTERN.search(text)
        if zip_match:
            found["zip_code"] = zip_match.group()
        return found


class MockScheduler:
    def __init__(self, offers: list[SlotOffer] | None = None) -> None:
        self.offers = offers if offers is not None else _default_offers()
        self.taken_slot_ids: set[str] = set()
        self.booked: list[tuple[str, str]] = []

    def list_slots(self, care_gap_code: str) -> list[SlotOffer]:
        return list(self.offers)

    def next_dates(self, care_gap_code: str, limit: int = 2) -> list[DateOffer]:
        days: dict[date, list[SlotOffer]] = {}
        for offer in self.offers:
            if offer.starts_at is None:
                continue
            day = offer.starts_at.date()
            if day not in days and len(days) >= limit:
                break
            days.setdefault(day, []).append(offer)
        return [DateOffer(day, slots) for day, slots in days.items()]

    def book(self, slot_id: str, patient_token: str) -> str:
        self.booked.append((slot_id, patient_token))
        return f"MOCK-{len(self.booked):04d}"


def _default_offers() -> list[SlotOffer]:
    return [
        SlotOffer("slot-1", "Thursday, November 12th at 10:30 in the morning, at Main Clinic"),
        SlotOffer("slot-2", "Friday, November 13th at 2 in the afternoon, at Main Clinic"),
    ]


class MockVoiceAgent:
    def __init__(self) -> None:
        self.transfers: list[tuple[str, str]] = []
        self.ended_calls: list[str] = []

    def transfer_to_person(self, live_call_id: str, target_name: str) -> None:
        self.transfers.append((live_call_id, target_name))

    def end_call(self, live_call_id: str) -> None:
        self.ended_calls.append(live_call_id)


class MockReminderSender:
    """Records each reminder instead of sending it (no SMS gateway or phone line in mock mode)."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []  # (patient_token, channel, message)

    def send(self, patient_token: str, phone_number: str, channel: str, message: str) -> None:
        self.sent.append((patient_token, channel, message))


class MockContentSearch:
    def find_approved(self, query: str) -> list[str]:
        return []
