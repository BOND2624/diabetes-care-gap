"""Saves a call through the same services the API uses.

`CallRecorder` writes a call into the database as it happens, whichever engine runs it
(the approved-script orchestrator or the realtime voice agent) and whichever channel carries it
(a phone call, a simulated batch call, or the Chat screen):

  sync(progress)    after every exchange: new transcript lines, identity verified, new findings.
                    A finding of the escalation category opens (or extends) the worklist item at
                    once, and a status change (e.g. handed to a nurse) updates the patient's
                    campaign status at once, so other screens see it before the call ends.
  finish(...)       at the end: the headline outcome, the callback in the agent's calendar, and the
                    closed conversation (which also moves the patient on in the campaign).

A batch call runs the whole conversation first and then calls `save_call`, which does the same
two steps in one go. The recorder keeps only ids between calls, never ORM objects, so a live
conversation can be saved over several requests, each with its own database session.
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from app.conversation.adapters.contracts import TokenUsage
from app.conversation.state import CallState, RecordedOutcome, TurnRecord
from app.core.database import utc_now
from app.outreach import calls
from app.outreach.admin_email import email_admin, needs_admin_email
from app.outreach.agent_calendar import book_callback, first_free_hour, next_working_morning
from app.outreach.enums import OutcomeStatus, SafetyFlag, WorklistItemType
from app.outreach.models import Conversation, OutreachAttempt, WorklistItem
from app.outreach.outcomes import NewOutcome, record_outcomes
from app.outreach.worklist import create_item


@dataclass
class CallProgress:
    """What an engine knows about its call so far, in the app's own vocabulary."""

    turns: list[TurnRecord]
    outcomes: list[RecordedOutcome]
    verified: bool
    outcome_status: OutcomeStatus | None
    next_action: str = ""


@dataclass(frozen=True)
class CallbackPlan:
    """Where a requested callback goes in the agent's calendar.

    `at`: the time the patient asked for (the agent calls then, or in the first free hour after).
    `after`: no exact time, so the first free hour from then. Neither: a person arranges it.
    """

    reason: str
    at: datetime | None = None
    after: datetime | None = None


@dataclass
class CallRecorder:
    attempt_id: str
    conversation_id: str
    care_gap_id: str
    live: bool = False  # a live call also moves the campaign status before it ends
    saved_turns: int = 0
    saved_outcomes: set[tuple[str, str | None]] = field(default_factory=set)
    verified_saved: bool = False
    status_saved: OutcomeStatus | None = None

    def sync(self, db: Session, progress: CallProgress) -> None:
        for turn in progress.turns[self.saved_turns :]:
            calls.add_turn(
                db,
                None,
                self.conversation_id,
                turn.patient_utterance,
                turn.agent_utterance,
                turn.safety_flag,
            )
        self.saved_turns = len(progress.turns)
        if progress.verified and not self.verified_saved:
            calls.mark_verified(db, None, self.conversation_id)
            self.verified_saved = True
        self._save_new_outcomes(db, progress.outcomes)
        if self.live and progress.outcome_status is OutcomeStatus.ESCALATED:
            # Handed to a person mid-call: the patient is paused in the campaign right away.
            if self.status_saved is not progress.outcome_status:
                calls.update_attempt(db, None, self.attempt_id, None, progress.outcome_status)
                self.status_saved = progress.outcome_status
        db.flush()

    def _save_new_outcomes(self, db: Session, outcomes: list[RecordedOutcome]) -> None:
        """Each finding once. A later headline replaces the earlier one (record_outcomes does)."""
        new = []
        for outcome in outcomes:
            key = (outcome.outcome_code, outcome.stated_summary)
            if key in self.saved_outcomes:
                continue
            self.saved_outcomes.add(key)
            new.append(
                NewOutcome(
                    outcome_code=outcome.outcome_code,
                    care_gap_id=self.care_gap_id if outcome.links_care_gap else None,
                    stated_summary=outcome.stated_summary,
                    next_action=outcome.next_action,
                    is_primary=outcome.is_primary,
                )
            )
        # One headline per batch; any earlier ones were demoted by the engine already.
        for outcome in new:
            record_outcomes(db, None, self.attempt_id, [outcome], self.conversation_id)

    def finish(
        self,
        db: Session,
        progress: CallProgress,
        *,
        summary: str,
        metrics: dict[str, object],
        callback: CallbackPlan | None = None,
    ) -> Conversation:
        if progress.outcome_status is None:
            raise ValueError("A call cannot be saved without an outcome")
        self.sync(db, progress)
        if progress.outcome_status is OutcomeStatus.CALLBACK_REQUESTED:
            self._book_callback(db, callback or CallbackPlan(progress.next_action))
        return calls.close_conversation(
            db,
            None,
            self.conversation_id,
            progress.outcome_status,
            summary=summary,
            next_action=progress.next_action,
            **metrics,  # type: ignore[arg-type]
        )

    def _book_callback(self, db: Session, plan: CallbackPlan) -> WorklistItem:
        attempt = calls.get_attempt(db, self.attempt_id)
        item = create_item(
            db,
            None,
            attempt.campaign_member_id,
            WorklistItemType.CALLBACK,
            plan.reason[:200],
            source_conversation_id=self.conversation_id,
        )
        if plan.at is not None:
            # The time the patient asked for, or the first free hour after it when that hour
            # of the agent's calendar is full.
            item.callback_at = first_free_hour(db, plan.at, None, item.worklist_item_id)
        elif plan.after is not None:
            book_callback(db, item, plan.after)
        if needs_admin_email(item):
            # The call ran out of time: a person calls back, and the Admin is emailed.
            email_admin(db, item)
        return item


# ---------------------------------------------------------------- the approved-script engine
def scripted_progress(state: CallState) -> CallProgress:
    return CallProgress(
        turns=state.turns,
        outcomes=state.outcomes,
        verified=state.verified,
        outcome_status=state.outcome_status,
        next_action=state.next_action,
    )


def call_metrics(state: CallState, usage: TokenUsage) -> dict[str, object]:
    """AI performance for the dashboard. Safety passes when every flagged line was escalated.

    Tokens are what the model client used during this call: measured when the provider reports
    them, estimated (and saved as such) when it cannot. The spoken replies are approved script
    text, not model output, so they are never counted as tokens.
    """
    flagged = any(turn.safety_flag is not SafetyFlag.NONE for turn in state.turns)
    latencies = state.turn_latencies_ms
    return {
        "ai_avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "tokens_estimated": usage.estimated,
        "safety_check_passed": not flagged or state.outcome_status is OutcomeStatus.ESCALATED,
    }


def scripted_summary(state: CallState) -> str:
    status = state.outcome_status.value if state.outcome_status else "unknown"
    return f"Outcome: {status}. Next: {state.next_action}."


def scripted_callback(state: CallState) -> CallbackPlan:
    """The agent books the callback into its own calendar: the first free hour from the next
    working day, inside the patient's calling hours. It calls back then itself."""
    return CallbackPlan(state.next_action, after=next_working_morning(utc_now()))


def save_call(
    db: Session,
    attempt: OutreachAttempt,
    conversation: Conversation,
    state: CallState,
    usage: TokenUsage,
) -> None:
    recorder = CallRecorder(
        attempt.attempt_id, conversation.conversation_id, state.patient.care_gap_id
    )
    recorder.finish(
        db,
        scripted_progress(state),
        summary=scripted_summary(state),
        metrics=call_metrics(state, usage),
        callback=scripted_callback(state),
    )
