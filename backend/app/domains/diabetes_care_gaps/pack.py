"""The diabetes pack. Shared code reaches it through load_pack, never by import."""

from app.domains.diabetes_care_gaps.questionnaire.questions import QUESTION_KEYS
from app.domains.diabetes_care_gaps.rules.campaign_rules import RULES
from app.domains.diabetes_care_gaps.rules.safety_phrases import SAFETY_PHRASES
from app.domains.diabetes_care_gaps.scripts.approved_text import GAP_PLAIN_WORDS, SCRIPTS
from app.domains.diabetes_care_gaps.seed.care_gaps import (
    CARE_GAP_SERVICES,
    CARE_GAP_TYPES,
    SERVICES,
)
from app.domains.diabetes_care_gaps.seed.simulated_calls import SIMULATED_CALLS
from app.domains.diabetes_care_gaps.seed.synthetic_patients import build_synthetic_patients
from app.domains.diabetes_care_gaps.seed.synthetic_slots import CLINIC_NAME, build_synthetic_slots
from app.outreach.pack import DomainPack

PACK = DomainPack(
    name="diabetes_care_gaps",
    clinic_name=CLINIC_NAME,
    rules=RULES,
    care_gap_types=CARE_GAP_TYPES,
    services=SERVICES,
    care_gap_services=CARE_GAP_SERVICES,
    scripts=SCRIPTS,
    gap_plain_words=GAP_PLAIN_WORDS,
    question_keys=QUESTION_KEYS,
    safety_phrases=SAFETY_PHRASES,
    synthetic_patients=build_synthetic_patients,
    synthetic_slots=build_synthetic_slots,
    simulated_calls=SIMULATED_CALLS,
)
