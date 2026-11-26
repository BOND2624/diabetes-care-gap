"""The contract a domain pack fills in, and the config-driven loader.

Shared code only ever sees these dataclasses. The pack is found by name at runtime, so a second
campaign type is a new folder under app/domains with no change here (BO-7).
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from importlib import import_module
from typing import Any

from app.core.config import get_settings


@dataclass(frozen=True)
class PackRules:
    require_voice_consent: bool
    require_program_member: bool
    exclude_existing_appointment: bool
    excluded_contact_preferences: tuple[str, ...]


@dataclass(frozen=True)
class DomainPack:
    name: str
    # The one clinic: the agent introduces itself with this name and books every visit there.
    clinic_name: str
    rules: PackRules
    care_gap_types: dict[str, str]  # code -> label
    services: dict[str, str]  # appointment service code -> label (every slot has one)
    care_gap_services: dict[str, str]  # care-gap code -> the service whose slots close it
    scripts: dict[str, dict[str, str]]  # language -> script key -> approved text
    gap_plain_words: dict[str, dict[str, str]]  # language -> code -> spoken name
    question_keys: tuple[str, ...]  # script keys, asked in order
    safety_phrases: dict[str, tuple[str, ...]]  # trigger -> lowercase phrases
    synthetic_patients: Callable[[], list[dict[str, Any]]]
    synthetic_slots: Callable[[], list[dict[str, Any]]]
    simulated_calls: tuple[tuple[str, ...], ...]  # patient lines used in mock mode


@lru_cache
def load_pack() -> DomainPack:
    return import_module(f"app.domains.{get_settings().domain_pack}.pack").PACK
