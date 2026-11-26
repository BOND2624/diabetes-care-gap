"""The email to the Admin when a person must call a patient back (the call's time limit)."""

import smtplib
from email.message import EmailMessage
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.core.config import get_settings
from app.outreach import admin_email
from app.outreach.enums import WorklistItemType
from app.outreach.worklist import create_item

REASON = "Call time limit reached: a person from the care team calls the patient back"


def person_callback(db: Session, running: dict[str, object]) -> object:
    item = create_item(
        db, None, running["member"].campaign_member_id,  # type: ignore[attr-defined]
        WorklistItemType.CALLBACK, REASON,
    )
    db.commit()
    return item


def audit_line(db: Session) -> str:
    [event] = db.scalars(
        select(AuditEvent).where(AuditEvent.action_type == admin_email.ACTION)
    ).all()
    return event.change_description


class FakeSmtp:
    sent: list[EmailMessage] = []

    def __init__(self, host: str, port: int, timeout: int) -> None:
        self.address = (host, port)

    def __enter__(self) -> "FakeSmtp":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def starttls(self) -> None:
        return None

    def login(self, username: str, password: str) -> None:
        return None

    def send_message(self, message: EmailMessage) -> None:
        FakeSmtp.sent.append(message)


def test_with_mail_settings_the_email_is_sent_to_the_configured_address(
    db: Session,
    running: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    mail_outbox: object,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(settings, "admin_alert_emails", "head.nurse@example.test, ops@example.test")
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    FakeSmtp.sent = []
    item = person_callback(db, running)

    assert admin_email.email_admin(db, item) == "sent"  # type: ignore[arg-type]
    [message] = FakeSmtp.sent
    assert message["To"] == "head.nurse@example.test, ops@example.test"
    assert " · sent · " in audit_line(db)
    assert not Path(str(mail_outbox)).exists()  # sent: nothing kept on disk


def test_a_sending_failure_keeps_the_email_and_never_stops_the_call(
    db: Session,
    running: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    mail_outbox: object,
) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise ConnectionRefusedError("no server")

    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example.test")
    monkeypatch.setattr(smtplib, "SMTP", refuse)
    item = person_callback(db, running)

    assert admin_email.email_admin(db, item) == "failed"  # type: ignore[arg-type]
    assert "sending failed (ConnectionRefusedError)" in audit_line(db)
    assert len(list(Path(str(mail_outbox)).glob("*.eml"))) == 1


def test_only_time_limit_items_need_an_email(db: Session, running: dict[str, object]) -> None:
    member_id = running["member"].campaign_member_id  # type: ignore[attr-defined]
    ordinary = create_item(db, None, member_id, WorklistItemType.CALLBACK, "Call back later")
    assert admin_email.needs_admin_email(ordinary) is False
    realtime = create_item(
        db, None, member_id, WorklistItemType.ESCALATION, "Call reached the time limit."
    )
    assert admin_email.needs_admin_email(realtime) is True
