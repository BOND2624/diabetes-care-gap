"""Conversation engines: what answers the patient during a live conversation.

Every live conversation (today the Chat screen; tomorrow a phone line) talks to one engine through
the same small, turn-based interface, and every engine reports what it knows in the same
`CallProgress`, which the shared `CallRecorder` writes to the database. So the channel can change
without touching the agent, and the agent can change without touching the records.

  scripted   the approved-script orchestrator (app/conversation/orchestrator.py): the same nodes,
             safety checks, scheduler and recorder the campaign batch calls use. Offline.
  realtime   the LLM voice agent brought over from the voice-agent project (app/voice_agent):
             prompt + code-checked tools + safety monitor. Needs the Azure OpenAI realtime model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from time import perf_counter
from typing import Protocol

from sqlalchemy.orm import Session

from app.ai.providers import get_model_client
from app.conversation.adapters.contracts import CallDateOffer, Choice, ModelClient
from app.conversation.adapters.database_scheduler import DatabaseScheduler
from app.conversation.orchestrator import handle_turn, human_joined, start_call
from app.conversation.recorder import (
    CallbackPlan,
    CallProgress,
    call_metrics,
    scripted_callback,
    scripted_progress,
    scripted_summary,
)
from app.conversation.state import CallState, CallStep, PatientContext
from app.conversation.tools import CallTools
from app.core.config import get_settings
from app.core.database import utc_now
from app.outreach.enums import OutcomeStatus
from app.outreach.pack import DomainPack
from app.voice_agent.zones import as_zone


@dataclass(frozen=True)
class LiveCallContext:
    """Who is being talked to, about what, in which campaign: read once when the call starts."""

    campaign_id: str
    campaign_member_id: str
    attempt_id: str
    conversation_id: str
    patient_id: str
    first_name: str
    date_of_birth: date
    zip_code: str
    phone_number: str
    language: str
    care_gap_id: str
    care_gap_code: str
    campaign_dates: tuple[date, date]
    timezone: str = "UTC"


@dataclass
class Exchange:
    """One turn of the conversation as the patient sees it."""

    replies: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    ended: bool = False
    waiting_for_person: bool = False  # handed to a person; the agent only holds the line now
    # Buttons under the agent's latest line (dates, times, confirm); empty when there are none.
    choices: list[Choice] = field(default_factory=list)


class AgentCallPlanner:
    """The agent's call calendar for a callback chosen in a chat (CallPlanner)."""

    def __init__(self, db: Session, context: LiveCallContext) -> None:
        self._db = db
        self._context = context

    def next_call_dates(self, limit: int = 2) -> list[CallDateOffer]:
        from app.outreach.agent_calendar import (
            TIMES_OFFERED,
            free_call_days,
            next_working_morning,
        )
        from app.outreach.models import Patient

        patient = self._db.get(Patient, self._context.patient_id)
        days = free_call_days(self._db, next_working_morning(utc_now()), patient, limit)
        # Says how many call slots are free that day; offers the first few as buttons.
        return [
            CallDateOffer(
                day, [moment.astimezone() for moment in times[:TIMES_OFFERED]], free=len(times)
            )
            for day, times in days
        ]

    def names_a_time(self, utterance: str) -> bool:
        from app.voice_agent.call_timing import parse_callback_text
        from app.voice_agent.config import load_clinic_config

        now = utc_now().astimezone(as_zone(self._context.timezone))
        # A bare "later" names no time ("call me later" is read as today at the default callback
        # time, which before that hour looked like a real choice): the patient picks one instead.
        words = re.sub(r"\blater\b", " ", utterance.lower())
        asked = parse_callback_text(now, words, load_clinic_config())
        return asked is not None and asked > now


@dataclass
class FinalRecord:
    progress: CallProgress
    summary: str
    metrics: dict[str, object]
    callback: CallbackPlan | None


class ConversationEngine(Protocol):
    name: str

    def start(self, db: Session) -> Exchange: ...  # the agent speaks first
    def patient_says(self, db: Session, text: str) -> Exchange: ...
    def hang_up(self, db: Session) -> Exchange: ...  # the patient's side closed the line
    def progress(self) -> CallProgress: ...
    def final(self, db: Session) -> FinalRecord: ...  # once ended: the record to close the call


class ScriptedEngine:
    name = "scripted"

    def __init__(
        self, context: LiveCallContext, pack: DomainPack, model: ModelClient | None = None
    ) -> None:
        self._context = context
        self._pack = pack
        self._model = model or get_model_client()
        self.state = CallState(
            patient=PatientContext(
                patient_token=context.patient_id,
                first_name=context.first_name,
                date_of_birth=context.date_of_birth,
                zip_code=context.zip_code,
                language=context.language,
                care_gap_code=context.care_gap_code,
                care_gap_id=context.care_gap_id,
            ),
            # Someone is reading: show concrete dates and times as buttons, not a list to say.
            pick_date_first=True,
        )
        self._last_patient_line = ""
        self.started_at = utc_now()  # the call's time limit counts from here

    def _tools(self, db: Session) -> CallTools:
        # A new scheduler per request: it books through that request's database session.
        scheduler = DatabaseScheduler(
            db,
            self._context.campaign_member_id,
            self._context.care_gap_id,
            self._context.conversation_id,
            self._context.campaign_dates,
        )
        return CallTools(
            model=self._model,
            scheduler=scheduler,
            pack=self._pack,
            calls=AgentCallPlanner(db, self._context),
        )

    def _exchange(self, reply: str | None) -> Exchange:
        ended = self.state.step is CallStep.ENDED
        return Exchange(
            replies=[reply] if reply else [],
            ended=ended,
            waiting_for_person=self.state.step is CallStep.AWAITING_HUMAN,
            choices=[] if ended else list(self.state.choices),
        )

    def start(self, db: Session) -> Exchange:
        return self._exchange(start_call(self.state, self._tools(db)))

    def patient_says(self, db: Session, text: str) -> Exchange:
        if self.state.step is CallStep.ENDED:
            return self._exchange(None)
        self._last_patient_line = text
        started = perf_counter()
        settings = get_settings()
        elapsed = (utc_now() - self.started_at).total_seconds()
        tools = self._tools(db)
        reply = handle_turn(self.state, text, tools, time_up=elapsed >= settings.max_call_seconds)
        if (
            elapsed >= settings.call_warning_seconds
            and not self.state.time_warned
            and not self.state.time_limited
            and self.state.step not in (CallStep.ENDED, CallStep.AWAITING_HUMAN)
        ):
            # Once, about 3 minutes before the limit: said after the agent's answer.
            self.state.time_warned = True
            left = max(1, round((settings.max_call_seconds - elapsed) / 60))
            warning = tools.say(self.state, "time_warning", minutes=str(left))
            reply = f"{reply} {warning}"
            self.state.turns[-1].agent_utterance = reply
        self.state.turn_latencies_ms.append((perf_counter() - started) * 1000)
        return self._exchange(reply)

    def hang_up(self, db: Session) -> Exchange:
        if self.state.step is CallStep.AWAITING_HUMAN:
            human_joined(self.state)  # the person who was asked for takes it from here
        elif self.state.step is not CallStep.ENDED:
            # Hung up before a decision: back to the retry queue, as for a dropped call.
            self.state.end_call(OutcomeStatus.UNREACHABLE, "CALL_DROPPED_PENDING", "Retry queue")
        return Exchange(ended=True)

    def progress(self) -> CallProgress:
        return scripted_progress(self.state)

    def final(self, db: Session) -> FinalRecord:
        return FinalRecord(
            progress=self.progress(),
            summary=scripted_summary(self.state),
            metrics=call_metrics(self.state, self._model.usage),
            callback=self._callback(),
        )

    def _callback(self) -> CallbackPlan:
        """'Call me tomorrow at 5 pm': the time the patient named, read with the voice agent's
        time rules. No usable time: the agent's first free hour from the next working day."""
        from app.voice_agent.call_timing import parse_callback_text
        from app.voice_agent.config import load_clinic_config

        if self.state.chosen_callback_at is not None:  # chosen from the free call times
            return CallbackPlan(self.state.next_action, at=self.state.chosen_callback_at)
        now = utc_now().astimezone(as_zone(self._context.timezone))
        asked: datetime | None = None
        if self._last_patient_line:
            asked = parse_callback_text(now, self._last_patient_line.lower(), load_clinic_config())
        if asked is not None and asked > now:
            return CallbackPlan(self.state.next_action, at=asked)
        return scripted_callback(self.state)
