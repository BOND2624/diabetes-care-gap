"""Foundry outbound call jobs behind the Dialer contract."""

from app.core.config import Settings


class FoundryTelephonyDialer:
    def __init__(self, settings: Settings) -> None:
        self._project_endpoint = settings.foundry_project_endpoint
        self._agent_name = settings.foundry_voice_agent_name
        self._connection_name = settings.foundry_telephony_connection_name
        self._caller_id = settings.foundry_telephony_caller_id

    def start_call(self, outreach_job_id: str) -> str:
        raise NotImplementedError("Connect once the Foundry project is available")
