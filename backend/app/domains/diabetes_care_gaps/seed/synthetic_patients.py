"""120 reproducible synthetic patients. Phone numbers use the fictional 555 range."""

import random
from datetime import date, time, timedelta
from typing import Any

from app.domains.diabetes_care_gaps.seed.care_gaps import CARE_GAP_TYPES
from app.outreach.patients import format_patient_id

PATIENT_COUNT = 120
FIRST_NAMES = (
    "Alex",
    "Jordan",
    "Taylor",
    "Morgan",
    "Casey",
    "Riley",
    "Jamie",
    "Avery",
    "Quinn",
    "Rowan",
    "Sam",
    "Dana",
    "Elena",
    "Mateo",
    "Lucia",
    "Carlos",
)
ZIP_CODES = ("10001", "10452", "11201", "07030", "19104", "02139")
GAP_CODES = tuple(CARE_GAP_TYPES)
# Chosen from the patient number, not the random generator, so adding them changed no other
# field. Migration 0009 gives existing patients the same values with the same formula.
LAST_NAMES = (
    "Smith", "Garcia", "Johnson", "Dsouza", "Lee", "Martinez", "Brown", "Patel",
    "Nguyen", "Rodriguez", "Wilson", "Lopez", "Kim", "Hernandez", "Thomas", "Sharma",
)  # fmt: skip
HOSPITALS = (
    "Riverside General Hospital",
    "Northside Medical Center",
    "St. Mary's Hospital",
    "Lakeview Community Hospital",
)


# Preferred calling hours, also chosen from the patient number (migration 0012 uses the same
# formula). Each window contains one of the default calling runs (09:00, 13:00, 17:00).
CALLING_WINDOWS: tuple[tuple[time, time] | None, ...] = (
    None,  # no preference: any time inside the campaign's window
    (time(9, 0), time(12, 0)),  # morning
    (time(12, 0), time(16, 0)),  # afternoon
    (time(16, 0), time(20, 0)),  # evening
)


def _english(generator: random.Random) -> str:
    """Every patient is English: the agent speaks English only. The random draw that used to pick
    a language is still made, so every other synthetic value stays the same as before."""
    generator.random()
    return "en"


def synthetic_last_name(number: int) -> str:
    return LAST_NAMES[(number * 7) % len(LAST_NAMES)]


def synthetic_calling_window(number: int) -> tuple[time, time] | None:
    return CALLING_WINDOWS[number % len(CALLING_WINDOWS)]


def synthetic_hospital(number: int) -> str:
    return HOSPITALS[(number * 3) % len(HOSPITALS)]


def build_synthetic_patients() -> list[dict[str, Any]]:
    generator = random.Random(2026)  # fixed seed: every environment gets the same cohort
    patients = []
    for number in range(1, PATIENT_COUNT + 1):
        gap_codes = generator.sample(GAP_CODES, generator.randint(1, 3))
        window = synthetic_calling_window(number)
        patients.append(
            {
                "patient_id": format_patient_id(number),
                "first_name": generator.choice(FIRST_NAMES),
                "last_name": synthetic_last_name(number),
                "hospital": synthetic_hospital(number),
                "phone_number": f"+1555{number:07d}",
                "date_of_birth": date(1945, 1, 1) + timedelta(days=generator.randint(0, 18000)),
                "zip_code": generator.choice(ZIP_CODES),
                "preferred_language": _english(generator),
                "contact_preference": generator.choices(
                    ("voice", "sms", "mail"), weights=(80, 12, 8)
                )[0],
                # The draw voice consent used is kept, so the rest of the data stays the same.
                "in_diabetes_program": (generator.random(), generator.random())[1] < 0.95,
                "calling_window_start": window[0] if window else None,
                "calling_window_end": window[1] if window else None,
                "care_gaps": [
                    (code, date(2026, 1, 1) + timedelta(days=generator.randint(0, 300)))
                    for code in gap_codes
                ],
            }
        )
    return patients
