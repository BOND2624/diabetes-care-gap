"""Day-before reminders: who gets one, in which language and channel, and that it is shown."""

from datetime import date, time, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.conversation.adapters.contracts import ReminderFailed
from app.conversation.adapters.mock import MockReminderSender
from app.conversation.reminders import send_due_reminders
from app.core.database import utc_now
from app.outreach import appointments
from app.outreach.appointments import BookingRequest
from app.outreach.enums import ContactPreference, VisitMode, WorkflowStatus
from app.outreach.models import Appointment, AppointmentSlot
from app.outreach.pack import load_pack
from tests.conftest import API

Headers = dict[str, str]


def book_in(db: Session, running: dict[str, object], days_ahead: int) -> Appointment:
    day = utc_now().astimezone().date() + timedelta(days=days_ahead)
    slot = AppointmentSlot(
        appointment_date=day,
        start_time=time(10, 0),
        end_time=time(10, 30),
        provider_name="Dr. Chen",
        location="Northside Primary Care, 45 Oak Avenue",
        service="eye_exam",
    )
    db.add(slot)
    db.flush()
    request = BookingRequest(
        campaign_member_id=running["member"].campaign_member_id,
        care_gap_id=running["gap"].care_gap_id,
        slot_id=slot.slot_id,
        visit_mode=VisitMode.IN_PERSON,
    )
    appointment = appointments.book(db, None, request)
    db.commit()
    return appointment


def test_a_visit_tomorrow_gets_one_reminder_and_it_is_recorded(
    db: Session, running: dict[str, object]
) -> None:
    appointment = book_in(db, running, days_ahead=1)
    sender = MockReminderSender()

    assert send_due_reminders(db, sender, load_pack()) == {
        "reminders_sent": 1,
        "reminders_not_sent": 0,
    }
    token, channel, message = sender.sent[0]
    assert (token, channel) == (running["patient"].patient_id, "voice")
    assert "Hi Alex" in message
    assert appointment.confirmation_id in message
    assert "Northside Primary Care" in message and "at 10 in the morning" in message
    assert appointment.reminder_sent_at is not None and appointment.reminder_channel == "voice"

    # The next run (13:00, 17:00) does not send it again.
    assert send_due_reminders(db, sender, load_pack())["reminders_sent"] == 0
    assert len(sender.sent) == 1


def test_a_visit_later_in_the_week_is_not_reminded_yet(
    db: Session, running: dict[str, object]
) -> None:
    book_in(db, running, days_ahead=3)
    sender = MockReminderSender()
    assert send_due_reminders(db, sender, load_pack())["reminders_sent"] == 0
    assert sender.sent == []


def test_texts_follow_the_patient_and_are_always_in_english(
    db: Session, running: dict[str, object]
) -> None:
    patient = running["patient"]
    patient.contact_preference = ContactPreference.SMS
    patient.preferred_language = "es"  # an old record: reminders are still English
    book_in(db, running, days_ahead=1)
    sender = MockReminderSender()
    send_due_reminders(db, sender, load_pack())
    _, channel, message = sender.sent[0]
    assert channel == "sms"
    assert message.startswith("Hi Alex, it's Northside Primary Care")


def test_a_patient_who_asked_not_to_be_contacted_gets_no_reminder(
    db: Session, running: dict[str, object]
) -> None:
    appointment = book_in(db, running, days_ahead=1)
    running["member"].workflow_status = WorkflowStatus.CLOSED  # "stop calling me"
    sender = MockReminderSender()
    assert send_due_reminders(db, sender, load_pack()) == {
        "reminders_sent": 0,
        "reminders_not_sent": 1,
    }
    assert sender.sent == [] and appointment.reminder_sent_at is None


def test_without_a_provider_nothing_is_marked_as_sent(
    db: Session, running: dict[str, object]
) -> None:
    appointment = book_in(db, running, days_ahead=1)
    assert send_due_reminders(db, None, load_pack())["reminders_not_sent"] == 1
    assert appointment.reminder_sent_at is None


def test_a_failed_send_is_tried_again_on_the_next_run(
    db: Session, running: dict[str, object]
) -> None:
    appointment = book_in(db, running, days_ahead=1)

    class FailingSender:
        def send(self, *_: str) -> None:
            raise ReminderFailed

    assert send_due_reminders(db, FailingSender(), load_pack())["reminders_not_sent"] == 1
    assert appointment.reminder_sent_at is None
    assert send_due_reminders(db, MockReminderSender(), load_pack())["reminders_sent"] == 1


def test_the_appointment_list_says_who_booked_and_whether_it_was_reminded(
    client: TestClient,
    db: Session,
    running: dict[str, object],
    staff_coordinator_headers: Headers,
) -> None:
    book_in(db, running, days_ahead=1)
    send_due_reminders(db, MockReminderSender(), load_pack())
    db.commit()
    row = client.get(f"{API}/appointments", headers=staff_coordinator_headers).json()[0]
    assert row["booked_in_conversation_id"] is None  # booked by a person, not during a call
    assert row["reminder_channel"] == "voice"
    assert date.fromisoformat(row["reminder_sent_at"][:10]) <= utc_now().date()
