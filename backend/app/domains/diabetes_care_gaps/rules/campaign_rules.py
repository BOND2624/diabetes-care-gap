"""Eligibility and exclusion rules for diabetes campaigns."""

from app.outreach.pack import PackRules

RULES = PackRules(
    require_voice_consent=True,
    require_program_member=True,
    exclude_existing_appointment=True,
    excluded_contact_preferences=("mail",),
)
