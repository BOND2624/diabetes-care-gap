"""Campaigns, the gaps they target and the patients they include or exclude."""

from datetime import date, time

from sqlalchemy import Date, ForeignKey, Integer, String, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import AuditColumns, Base, enum_column, new_id
from app.outreach.enums import CampaignMode, CampaignStatus, EligibilityStatus, WorkflowStatus


class Campaign(AuditColumns, Base):
    __tablename__ = "campaigns"

    campaign_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_name: Mapped[str] = mapped_column(String(200))
    # What the campaign is for, in a sentence or two (optional).
    description: Mapped[str] = mapped_column(String(1000), default="", server_default="")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    calling_window_start: Mapped[time] = mapped_column(Time)
    calling_window_end: Mapped[time] = mapped_column(Time)
    max_attempts: Mapped[int] = mapped_column(Integer)
    daily_call_limit: Mapped[int] = mapped_column(Integer)
    status: Mapped[CampaignStatus] = mapped_column(
        enum_column(CampaignStatus), default=CampaignStatus.DRAFT
    )
    # Automated: at each planned time the agent talks to a simulated patient (a chat model playing
    # the patient's scenario), so a whole campaign runs on its own. Normal: calls as usual.
    mode: Mapped[CampaignMode] = mapped_column(
        enum_column(CampaignMode), default=CampaignMode.NORMAL, server_default="normal"
    )
    created_by: Mapped[str] = mapped_column(ForeignKey("app_users.user_id"))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("app_users.user_id"))


class CampaignCareGap(AuditColumns, Base):
    __tablename__ = "campaign_care_gaps"

    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.campaign_id"), primary_key=True)
    care_gap_code: Mapped[str] = mapped_column(
        ForeignKey("care_gap_types.care_gap_code"), primary_key=True
    )


class CampaignMember(AuditColumns, Base):
    __tablename__ = "campaign_members"
    __table_args__ = (UniqueConstraint("campaign_id", "patient_id"),)

    campaign_member_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.campaign_id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.patient_id"))
    eligibility_status: Mapped[EligibilityStatus] = mapped_column(enum_column(EligibilityStatus))
    # Latest outreach state, or the exclusion reason for an excluded member.
    member_status: Mapped[str] = mapped_column(String(60), default="not_contacted")
    workflow_status: Mapped[WorkflowStatus] = mapped_column(
        enum_column(WorkflowStatus), default=WorkflowStatus.OPEN
    )
    # Automated campaigns only: what the simulated patient does (app.conversation.simulation).
    scenario: Mapped[str | None] = mapped_column(String(40))
