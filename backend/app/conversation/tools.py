"""What every node may use: the providers and the pack's approved text."""

from dataclasses import dataclass

from app.conversation.adapters.contracts import CallPlanner, ModelClient, Scheduler
from app.conversation.state import CallState
from app.outreach.pack import DomainPack

LANGUAGE = "en"  # the agent speaks English only, whatever language is on the patient's record


@dataclass(frozen=True)
class CallTools:
    model: ModelClient
    scheduler: Scheduler
    pack: DomainPack
    calls: CallPlanner | None = None  # the agent's call calendar (live chat callbacks)

    def say(self, state: CallState, script_key: str, **values: str) -> str:
        """The only way to produce speech, so only approved text can be spoken."""
        return self.pack.scripts[LANGUAGE][script_key].format(**values)

    def gap_words(self, state: CallState) -> str:
        return self.pack.gap_plain_words[LANGUAGE][state.patient.care_gap_code]

    def intent(self, utterance: str) -> str:
        return self.model.extract(utterance, "intent")["intent"]
