"""Small text helpers shared by the classifiers and guardrails."""
import re
import unicodedata

# Typed or transcribed contractions without their apostrophe ("can t talk", "dont call", "im busy"), so a
# pattern written as "can't" still matches what the patient actually typed.
_NEGATIVE_STEMS = "can|don|won|isn|wasn|didn|doesn|haven|hasn|couldn|wouldn|shouldn|aren"
_CONTRACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"\b({_NEGATIVE_STEMS})\s+t\b"), r"\1't"),
    (re.compile(rf"\b({_NEGATIVE_STEMS})t\b"), r"\1't"),
    (re.compile(r"\bim\b"), "i'm"),
    (re.compile(r"\bive\b"), "i've"),
]


def normalize(text: str) -> str:
    """Lower-case, unify apostrophes, drop accents and repair typed contractions, so 'Don’t', "don't",
    'dont' and 'don t' match the same pattern, and 'dolor de pecho' matches with or without accents."""
    lowered = text.lower().replace("’", "'").replace("‘", "'").replace("`", "'")
    folded = "".join(c for c in unicodedata.normalize("NFD", lowered) if not unicodedata.combining(c))
    for pattern, replacement in _CONTRACTIONS:
        folded = pattern.sub(replacement, folded)
    return re.sub(r"\s+", " ", folded).strip()


def compile_patterns(patterns: tuple[str, ...]) -> list[re.Pattern[str]]:
    return [re.compile(pattern) for pattern in patterns]


def matches_any(text: str, patterns: list[re.Pattern[str]]) -> bool:
    return any(pattern.search(text) for pattern in patterns)
