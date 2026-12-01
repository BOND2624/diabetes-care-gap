"""One row per call, per connected conversation, per transcript line and per finding."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import AuditColumns, Base, enum_column, new_id, utc_now
from app.outreach.enums import CallResult, OutcomeCategory, OutcomeStatus, SafetyFlag


class OutreachAttempt(AuditColumns, Base):
    __tablename__ = "outreach_attempts"

    attempt_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_member_id: Mapped[str] = mapped_column(
        ForeignKey("campaign_members.campaign_member_id"), index=True
    )
    dialed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )
    call_result: Mapped[CallResult | None] = mapped_column(enum_column(CallResult))
    outcome_status: Mapped[OutcomeStatus | None] = mapped_column(enum_column(OutcomeStatus))


class Conversation(AuditColumns, Base):
    __tablename__ = "conversations"
    # One conversation per connected call (database design: attempt 1 -- 1 conversation).
    __table_args__ = (UniqueConstraint("attempt_id", name="uq_conversations_attempt_id"),)

    conversation_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("outreach_attempts.attempt_id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_passed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)
    outcome_status: Mapped[OutcomeStatus | None] = mapped_column(enum_column(OutcomeStatus))
    next_action: Mapped[str | None] = mapped_column(Text)
    ai_avg_latency_ms: Mapped[int | None] = mapped_column(Integer)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    # Of prompt_tokens, how many the provider served from its prompt cache (cheaper and faster).
    cached_prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    # True when the token counts are an estimate (mock model), not what the provider reported.
    tokens_estimated: Mapped[bool | None] = mapped_column(Boolean)
    safety_check_passed: Mapped[bool | None] = mapped_column(Boolean)
    # Where the conversation happened: "voice" (a call) or "chat" (the Chat screen). Both go
    # through the same agent and are saved the same way.
    channel: Mapped[str] = mapped_column(String(20), default="voice", server_default="voice")
    # Which engine answered: "scripted" (approved-script orchestrator) or "realtime" (LLM agent).
    agent_engine: Mapped[str | None] = mapped_column(String(20))


class ConversationTurn(AuditColumns, Base):
    __tablename__ = "conversation_turns"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id", "sequence_number", name="uq_conversation_turns_sequence"
        ),
    )

    turn_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.conversation_id"), index=True
    )
    sequence_number: Mapped[int] = mapped_column(Integer)
    patient_utterance: Mapped[str | None] = mapped_column(Text)  # always redacted
    agent_utterance: Mapped[str | None] = mapped_column(Text)
    safety_flag: Mapped[SafetyFlag] = mapped_column(
        enum_column(SafetyFlag), default=SafetyFlag.NONE
    )


class CallOutcomeCode(AuditColumns, Base):
    __tablename__ = "call_outcome_codes"

    outcome_code: Mapped[str] = mapped_column(String(60), primary_key=True)
    category: Mapped[OutcomeCategory] = mapped_column(enum_column(OutcomeCategory), index=True)
    label: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class CallOutcome(AuditColumns, Base):
    __tablename__ = "call_outcomes"
    __table_args__ = (
        # Exactly one headline per call, enforced by the database as well as the endpoint.
        Index(
            "uq_call_outcomes_one_primary",
            "attempt_id",
            unique=True,
            postgresql_where=text("is_primary"),
            sqlite_where=text("is_primary"),
        ),
    )

    call_outcome_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("outreach_attempts.attempt_id"), index=True)
    conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversations.conversation_id"))
    care_gap_id: Mapped[str | None] = mapped_column(ForeignKey("patient_care_gaps.care_gap_id"))
    outcome_code: Mapped[str] = mapped_column(
        ForeignKey("call_outcome_codes.outcome_code"), index=True
    )
    stated_summary: Mapped[str | None] = mapped_column(Text)  # always redacted
    next_action: Mapped[str | None] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
