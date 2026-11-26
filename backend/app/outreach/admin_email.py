"""The email to the Admin when a person must call a patient back (human in the loop).

A call or chat lasts at most 10 minutes. At the limit the agent says it cannot hold any longer,
the patient picks a time, and a PERSON from the care team calls back. The Admin gets an email so
that call is not missed:

    To:      ADMIN_ALERT_EMAILS, or else every active Admin user
    Subject: Action needed: call MRN-012 back on Tuesday 24 November at 10:30 AM
    Body:    patient (MRN only), campaign, care gap, the time chosen, the worklist item, who it
             was assigned to, and a link that opens the item in the app

The email carries the MRN only (no name, phone number or health details): the person opens the
app to see the rest.

Without SMTP settings nothing leaves the server: the email is saved as an .eml file in
MAIL_OUTBOX_DIR (it opens in Outlook or Mail exactly as it would arrive) and the Audit Log says
"not sent". Add SMTP_HOST (and the username and password) to .env and the same emails are sent;
no code change. A failure to send never stops the call from being saved.
"""

import logging
import smtplib
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.access.models import AppUser
from app.core.config import get_settings
from app.core.database import as_utc
from app.outreach.enums import AppRole
from app.outreach.models import Campaign, CampaignCareGap, CampaignMember, WorklistItem

logger = logging.getLogger(__name__)

ACTION = "email.admin_alert"
# Worklist reasons that mean "a person calls this patient back because time ran out": the
# approved-script agent's callback, and the realtime agent's escalation.
TIME_LIMIT_REASONS = ("Call time limit reached", "Call reached the time limit")


def needs_admin_email(item: WorklistItem) -> bool:
    return item.reason.startswith(TIME_LIMIT_REASONS)


def recipients(db: Session) -> list[str]:
    configured = [
        address.strip() for address in get_settings().admin_alert_emails.split(",")
        if address.strip()
    ]
    if configured:
        return configured
    admins = db.scalars(
        select(AppUser.email).where(AppUser.role == AppRole.ADMIN, AppUser.is_active.is_(True))
    )
    return sorted(admins)


def _when(moment: datetime | None) -> str:
    if moment is None:
        return "as soon as possible (no time was chosen)"
    local = as_utc(moment).astimezone()
    return f"{local:%A} {local.day} {local:%B} at {local:%I:%M %p}".replace(" 0", " ")


def build_message(db: Session, item: WorklistItem, to: list[str]) -> EmailMessage:
    settings = get_settings()
    member = db.get(CampaignMember, item.campaign_member_id)
    campaign = db.get(Campaign, member.campaign_id) if member else None
    gaps = (
        db.scalars(
            select(CampaignCareGap.care_gap_code).where(
                CampaignCareGap.campaign_id == campaign.campaign_id
            )
        ).all()
        if campaign
        else []
    )
    assignee = db.get(AppUser, item.claimed_by) if item.claimed_by else None  # the assignee
    holder = assignee.full_name if assignee else "nobody yet - please assign it"
    mrn = member.patient_id if member else "unknown patient"
    reference = f"WL-{item.worklist_item_id[:8].upper()}"
    when = _when(item.callback_at)
    link = f"{settings.app_url.rstrip('/')}/worklist?item={item.worklist_item_id}"

    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = ", ".join(to)
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain="care-outreach")
    message["Subject"] = f"Action needed: call {mrn} back on {when}"
    message.set_content(
        "\n".join(
            [
                "Hello,",
                "",
                "A call with a patient reached its 10-minute time limit. The voice agent told the",
                "patient it could not hold any longer, and the patient chose a time for a person",
                "from the care team to call them back. The agent will not make this call itself.",
                "",
                f"  Patient (MRN):    {mrn}",
                f"  Campaign:         {campaign.campaign_name if campaign else '-'}",
                f"  Care gap:         {', '.join(gaps) or '-'}",
                f"  Call back on:     {when}",
                f"  Worklist item:    {reference}",
                f"  Assigned to:      {holder}",
                "",
                f"Open the item: {link}",
                "",
                "Please make sure someone calls the patient at that time, then resolve the item",
                "in the Worklist.",
                "",
                "This email was sent automatically by Care Gap Outreach. It contains the patient's",
                "MRN only; open the app for the details.",
            ]
        )
    )
    return message


def _save_to_outbox(message: EmailMessage, item: WorklistItem) -> Path:
    folder = Path(get_settings().mail_outbox_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = folder / f"{stamp}-admin-alert-WL-{item.worklist_item_id[:8].upper()}.eml"
    path.write_bytes(bytes(message))
    return path.resolve()


def _send(message: EmailMessage) -> None:
    settings = get_settings()
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
        if settings.smtp_starttls:
            server.starttls()
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)


def email_admin(db: Session, item: WorklistItem) -> str:
    """Sends (or, without mail settings, saves) the email for a person callback and records it
    in the Audit Log. Returns the status: sent, not_sent (no mail settings), failed or
    no_recipient. Never raises: the call is saved whatever happens to the email."""
    to = recipients(db)
    reference = f"WL-{item.worklist_item_id[:8].upper()}"
    if not to:
        status, detail = "no_recipient", "no active Admin user and no ADMIN_ALERT_EMAILS"
    else:
        message = build_message(db, item, to)
        detail = f"to {', '.join(to)} · subject: {message['Subject']}"
        if not get_settings().smtp_host:
            path = _save_to_outbox(message, item)
            status = "not_sent"
            detail += f" · no mail settings (SMTP_HOST): saved to {path}"
        else:
            try:
                _send(message)
                status = "sent"
            except (OSError, smtplib.SMTPException) as error:
                logger.warning("Admin email for %s was not sent: %s", reference, error)
                path = _save_to_outbox(message, item)
                status = "failed"
                detail += f" · sending failed ({type(error).__name__}): saved to {path}"
    log_audit(db, None, ACTION, "worklist_item", item.worklist_item_id,
              f"{reference} · {status} · {detail}")
    return status
