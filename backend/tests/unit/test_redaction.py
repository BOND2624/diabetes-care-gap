import pytest

from app.core.redaction import redact


@pytest.mark.parametrize(
    "text,hidden",
    [
        ("call 212-555-0199", "0199"),
        ("born 05/17/1960", "1960"),
        ("born 1960-05-17", "1960"),
        ("zip 10001", "10001"),
        ("mail a.b@example.com", "example"),
    ],
)
def test_redact_identifier_removed(text: str, hidden: str) -> None:
    assert hidden not in redact(text)


def test_redact_plain_text_unchanged() -> None:
    assert redact("I have no ride to the clinic") == "I have no ride to the clinic"
