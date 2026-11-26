"""One patient's calls, newest first, each with its summary and what the patient raised."""

from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.outreach.enums import OutcomeCategory
from app.outreach.models import (
    CallOutcome,
    CallOutcomeCode,
    Campaign,
    CampaignMember,
    Conversation,
    OutreachAttempt,
)


def call_history(db: Session, patient_id: str) -> list[dict[str, Any]]:
    attempts = db.execute(
        select(OutreachAttempt, Campaign.campaign_id, Campaign.campaign_name, Conversation)
        .join(
            CampaignMember, CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id
        )
        .join(Campaign, Campaign.campaign_id == CampaignMember.campaign_id)
        .outerjoin(Conversation, Conversation.attempt_id == OutreachAttempt.attempt_id)
        .where(CampaignMember.patient_id == patient_id)
        .order_by(OutreachAttempt.dialed_at.desc())
    ).all()
    attempt_ids = [row[0].attempt_id for row in attempts]

    findings: dict[str, list[tuple[CallOutcome, CallOutcomeCode]]] = defaultdict(list)
    if attempt_ids:
        rows = db.execute(
            select(CallOutcome, CallOutcomeCode)
            .join(CallOutcomeCode, CallOutcomeCode.outcome_code == CallOutcome.outcome_code)
            .where(CallOutcome.attempt_id.in_(attempt_ids))
        ).all()
        for outcome, code in rows:
            findings[outcome.attempt_id].append((outcome, code))

    history = []
    for attempt, campaign_id, campaign_name, conversation in attempts:
        found = findings[attempt.attempt_id]
        primary = next(((o, c) for o, c in found if o.is_primary), None)
        history.append(
            {
                "attempt_id": attempt.attempt_id,
                "dialed_at": attempt.dialed_at,
                "campaign_id": campaign_id,
                "campaign_name": campaign_name,
                "call_result": attempt.call_result,
                "outcome_status": attempt.outcome_status,
                "primary_outcome_code": primary[1].outcome_code if primary else None,
                "primary_outcome_label": primary[1].label if primary else None,
                "conversation_id": conversation.conversation_id if conversation else None,
                "verified": bool(conversation and conversation.verification_passed_at),
                "summary": conversation.summary if conversation else None,
                "next_action": (
                    conversation.next_action
                    if conversation and conversation.next_action
                    else (primary[0].next_action if primary else None)
                ),
                "barriers": [c.label for _, c in found if c.category is OutcomeCategory.BARRIER],
                "escalations": [
                    c.label for _, c in found if c.category is OutcomeCategory.ESCALATION
                ],
            }
        )
    return history
