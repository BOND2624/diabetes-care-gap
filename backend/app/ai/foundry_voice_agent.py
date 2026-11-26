"""Microsoft Foundry voice agent behind the VoiceAgent contract.

Foundry handles speech recognition, speech synthesis and turn-taking. Our orchestrator stays the
conversation engine: the voice agent is a `kind: voice` wrapper pointing at a hosted agent, which
receives the patient's words as text and returns approved script text. Without that engine the
agent's own model would write what is spoken, and that would break the approved-text rule.
"""

from app.core.config import Settings


class FoundryVoiceAgent:
    def __init__(self, settings: Settings) -> None:
        self._project_endpoint = settings.foundry_project_endpoint
        self._agent_name = settings.foundry_voice_agent_name
        self._agent_version = settings.foundry_voice_agent_version

    def transfer_to_person(self, live_call_id: str, target_name: str) -> None:
        raise NotImplementedError("Connect once the Foundry project is available")

    def end_call(self, live_call_id: str) -> None:
        raise NotImplementedError("Connect once the Foundry project is available")
