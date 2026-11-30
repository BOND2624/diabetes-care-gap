"""A Browser call: the realtime voice agent calls a real campaign patient, heard and answered
through the browser's microphone.

It is the Chat's conversation, out loud. The same `RealtimeEngine` runs (prompt, code-checked
tools, safety monitor, greeting and conduct gates, the end-of-call self-check) on an audio line
instead of the chat's text line, and the same records are written: an outreach attempt and a
conversation, identity checked against the patient's file, bookings in the real appointment
slots, coded outcomes, Worklist items, callbacks in the agent's calendar, and the Admin email
when a person must call back. The patient then moves on in the campaign exactly as after a chat.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from app.conversation.live.engines import LiveCallContext
from app.conversation.live.realtime_engine import RealtimeEngine, _next_action, callback_hours
from app.outreach.models import Conversation
from app.telephony.contract import MediaChannel
from app.voice_agent.config import AgentSettings
from app.voice_agent.domain import Disposition
from app.voice_agent.realtime.connection import RealtimeConnector
from app.voice_agent.zones import as_zone

ConnectorFactory = Callable[[AgentSettings], RealtimeConnector]
_connector_factory: ConnectorFactory | None = None


def use_connector_factory(factory: ConnectorFactory | None) -> None:
    """Tests plug in a stand-in realtime model here."""
    global _connector_factory
    _connector_factory = factory


def is_available(settings: AgentSettings) -> bool:
    return _connector_factory is not None or settings.realtime.is_configured


def engine_builder(
    db: Session, line: MediaChannel, settings: AgentSettings
) -> Callable[[LiveCallContext, int], RealtimeEngine]:
    """Builds the call's engine once the conversation exists: always the realtime model (the
    voice deployment), whatever AGENT_ENGINE says for the Chat."""

    def build(context: LiveCallContext, prior_attempts: int) -> RealtimeEngine:
        return RealtimeEngine(
            context,
            settings,
            callback_hours(db, settings.timezone),
            prior_attempts=prior_attempts,
            connector=_connector_factory(settings) if _connector_factory else None,
            line=line,
        )

    return build


def summary(db: Session, engine: RealtimeEngine, zone: str, conversation_id: str) -> dict:
    """What the call came to, for the page: the record as saved."""
    record = engine.record
    disposition = record.disposition or (
        Disposition.ESCALATED if record.escalations else Disposition.INCOMPLETE
    )
    conversation = db.get(Conversation, conversation_id)
    return {
        "conversation_id": conversation_id,
        "verified": record.identity_verified,
        "outcome": disposition.value,
        "outcome_status": (
            conversation.outcome_status.value
            if conversation is not None and conversation.outcome_status
            else None
        ),
        "next_action": _next_action(disposition, record).value,
        "appointment": record.appointment.spoken(zone) if record.appointment else None,
        "callback": (
            record.callback.callback_at.astimezone(as_zone(zone)).strftime("%A %d %B, %H:%M")
            if record.callback
            else None
        ),
        "escalations": [escalation.reason.value for escalation in record.escalations],
        "barriers": [barrier.value for barrier in record.barriers],
        "safety_interventions": list(record.safety_interventions),
        "summary": conversation.summary if conversation is not None else None,
    }
