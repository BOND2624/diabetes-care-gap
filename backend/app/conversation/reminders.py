"""Day-before reminders for booked visits. The "Send reminders" next action, carried out.

Each booked visit that starts tomorrow (clinic local date) gets one reminder, in English, by text
message when they prefer texts and by an automated call otherwise (a letter
cannot arrive in a day). A patient who asked not to be contacted ("stop calling me": closed in
their campaigns) gets none. The send time and channel are saved on the appointment,
so a reminder is never sent twice and staff can see that it went out.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.conversation.adapters.contracts import ReminderFailed, ReminderSender
from app.conversation.adapters.database_scheduler import spoken_slot
from app.core.database import as_utc, stamp, utc_now
from app.outreach.enums import AppointmentStatus, CareGapStatus, ContactPreference, WorkflowStatus
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CampaignMember,
    Patient,
    PatientCareGap,
)
from app.outreach.pack import DomainPack

LANGUAGE = "en"  # reminders, like calls, are in English only


def reminder_channel(patient: Patient) -> str:
    return "sms" if patient.contact_preference is ContactPreference.SMS else "voice"


def _due(db: Session, moment: datetime) -> list[Appointment]:
    """Booked, not yet reminded, starting tomorrow in clinic local time."""
    tomorrow = moment.astimezone().date() + timedelta(days=1)
    rows = db.scalars(
        select(Appointment).where(
            Appointment.status == AppointmentStatus.BOOKED,
            Appointment.reminder_sent_at.is_(None),
        )
    ).all()
    return [row for row in rows if as_utc(row.appointment_start).astimezone().date() == tomorrow]


def send_due_reminders(
    db: Session, sender: ReminderSender | None, pack: DomainPack, moment: datetime | None = None
) -> dict[str, int]:
    """Returns counts. Without a sender (no provider connected yet) nothing is sent or marked."""
    moment = moment or utc_now()
    due = _due(db, moment)
    counts = {"reminders_sent": 0, "reminders_not_sent": 0}
    if sender is None:
        counts["reminders_not_sent"] = len(due)
        return counts
    for appointment in due:
        member = db.get(CampaignMember, appointment.campaign_member_id)
        patient = db.get(Patient, member.patient_id) if member else None
        slot = db.get(AppointmentSlot, appointment.slot_id)
        gap = db.get(PatientCareGap, appointment.care_gap_id)
        # "Stop calling me" closes the patient in their campaigns: no reminder either.
        stopped = member is not None and member.workflow_status is WorkflowStatus.CLOSED
        # Reminder gates (scenarios 27-31): only BOOKED visits are due, so completed, cancelled
        # and moved ones never are; a care gap already closed (or missing: nothing to check it
        # against) gets none.
        if (patient is None or slot is None or stopped
                or gap is None or gap.status is CareGapStatus.CLOSED):
            counts["reminders_not_sent"] += 1
            continue
        message = pack.scripts[LANGUAGE]["appointment_reminder"].format(
            first_name=patient.first_name,
            slot=spoken_slot(slot.appointment_date, slot.start_time, slot.location),
            confirmation_id=appointment.confirmation_id,
        )
        channel = reminder_channel(patient)
        try:
            sender.send(patient.patient_id, patient.phone_number, channel, message)
        except ReminderFailed:
            counts["reminders_not_sent"] += 1  # left unmarked: tried again on the next run
            continue
        appointment.reminder_sent_at = moment
        appointment.reminder_channel = channel
        stamp(appointment, None)
        log_audit(
            db, None, "appointment.reminder", "appointment", appointment.appointment_id, channel
        )
        counts["reminders_sent"] += 1
    return counts
