"""Shared packages must never import app.domains."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
SHARED = [
    "core", "api", "access", "outreach", "conversation", "reporting", "ai",
    "voice_agent", "telephony",
]
PATTERN = re.compile(r"^\s*(from|import)\s+app\.domains\b", re.MULTILINE)


def test_shared_code_does_not_import_domains() -> None:
    offenders = [
        str(source_file.relative_to(APP))
        for pkg in SHARED
        for source_file in (APP / pkg).rglob("*.py")
        if PATTERN.search(source_file.read_text(encoding="utf-8"))
    ]
    assert not offenders, f"Shared code imports app.domains: {offenders}"
