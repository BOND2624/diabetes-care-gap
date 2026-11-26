"""What the model may return. These fixed answers are all the orchestrator ever acts on."""

VERIFICATION = "verification"
INTENT = "intent"
BARRIER = "barrier"
SELECTION = "selection"

# Schema name -> field -> allowed answers. An empty tuple means free text in the stated format.
EXTRACTION_SCHEMAS: dict[str, dict[str, tuple[str, ...]]] = {
    VERIFICATION: {"date_of_birth": (), "zip_code": ()},
    INTENT: {
        "intent": (
            "yes",
            "no",
            "later",
            "already_done",
            "wrong_person",
            "third_party",
            "unclear",
        )
    },
    BARRIER: {
        "barrier": (
            "transportation",
            "cost",
            "scheduling",
            "medication_access",
            "health_literacy",
            "language",
            "none",
        )
    },
    SELECTION: {"selection": ("0", "1", "2", "")},
}
