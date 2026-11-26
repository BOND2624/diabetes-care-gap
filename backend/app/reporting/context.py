"""Who and which campaign a row is about, looked up in one query per list (no N+1)."""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AppUser
from app.outreach.models import Campaign, CampaignMember, OutreachAttempt, Patient


@dataclass(frozen=True)
class MemberContext:
    patient_id: str  # the MRN
    campaign_id: str
    campaign_name: str
    patient_name: str = ""
    hospital: str = ""


def member_context(db: Session, member_ids: Iterable[str]) -> dict[str, MemberContext]:
    ids = set(member_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(
            CampaignMember.campaign_member_id,
            CampaignMember.patient_id,
            Campaign.campaign_id,
            Campaign.campaign_name,
            Patient.first_name,
            Patient.last_name,
            Patient.hospital,
        )
        .join(Campaign, Campaign.campaign_id == CampaignMember.campaign_id)
        .join(Patient, Patient.patient_id == CampaignMember.patient_id)
        .where(CampaignMember.campaign_member_id.in_(ids))
    )
    return {
        row[0]: MemberContext(row[1], row[2], row[3], f"{row[4]} {row[5]}".strip(), row[6])
        for row in rows
    }


def attempt_members(db: Session, attempt_ids: Iterable[str]) -> dict[str, str]:
    """attempt_id -> campaign_member_id."""
    ids = set(attempt_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(OutreachAttempt.attempt_id, OutreachAttempt.campaign_member_id).where(
            OutreachAttempt.attempt_id.in_(ids)
        )
    )
    return {key: value for key, value in rows}


def user_names(db: Session, user_ids: Iterable[str | None]) -> dict[str, str]:
    ids = {user_id for user_id in user_ids if user_id}
    if not ids:
        return {}
    rows = db.execute(select(AppUser.user_id, AppUser.full_name).where(AppUser.user_id.in_(ids)))
    return {key: value for key, value in rows}
