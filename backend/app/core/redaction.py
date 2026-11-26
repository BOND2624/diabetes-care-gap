"""Removes identifiers from patient words before they are stored."""

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
DATE = re.compile(r"\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b")
LONG_NUMBER = re.compile(r"\b(?:\d[\s-]?){5,}\b")


def redact(text: str) -> str:
    text = EMAIL.sub("[email]", text)
    text = DATE.sub("[date]", text)
    return LONG_NUMBER.sub("[number]", text)
