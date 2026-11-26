"""Importing this package registers every outreach table with the shared metadata."""

from app.outreach.models.appointments import Appointment, AppointmentSlot
from app.outreach.models.calls import (
    CallOutcome,
    CallOutcomeCode,
    Conversation,
    ConversationTurn,
    OutreachAttempt,
)
from app.outreach.models.campaigns import Campaign, CampaignCareGap, CampaignMember
from app.outreach.models.patients import CareGapType, Patient, PatientCareGap
from app.outreach.models.worklist import WorklistItem

__all__ = [
    "Appointment",
    "AppointmentSlot",
    "CallOutcome",
    "CallOutcomeCode",
    "Campaign",
    "CampaignCareGap",
    "CampaignMember",
    "CareGapType",
    "Conversation",
    "ConversationTurn",
    "OutreachAttempt",
    "Patient",
    "PatientCareGap",
    "WorklistItem",
]
