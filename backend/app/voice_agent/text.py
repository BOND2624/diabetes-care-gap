"""Small text helpers shared by the classifiers and guardrails."""
import re


def normalize(text: str) -> str:
    """Lower-case and unify apostrophes so 'Don’t' and "don't" match the same pattern."""
    return text.lower().replace("’", "'").strip()


def compile_patterns(patterns: tuple[str, ...]) -> list[re.Pattern[str]]:
    return [re.compile(pattern) for pattern in patterns]


def matches_any(text: str, patterns: list[re.Pattern[str]]) -> bool:
    return any(pattern.search(text) for pattern in patterns)
