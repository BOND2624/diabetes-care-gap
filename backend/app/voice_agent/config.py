"""Settings the voice agent needs, read from the app's Settings (one .env for the whole system)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.config import Settings, get_settings
from app.voice_agent import zones
from app.voice_agent.clinic import ClinicConfig, load_clinic

logger = logging.getLogger(__name__)

CLINIC_FILE = Path(__file__).with_name("clinic.json")


@dataclass(frozen=True)
class RealtimeModelSettings:
    """Azure OpenAI realtime (speech-to-speech) model, e.g. a gpt-realtime-mini deployment."""

    endpoint: str
    api_key: str
    deployment: str
    websocket_url_override: str
    voice: str
    transcription_model: str
    transcription_language: str = "en"
    turn_detection: str = "semantic_vad"
    vad_eagerness: str = "low"
    noise_reduction: str = "near_field"

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and (self.websocket_url_override or (self.endpoint and self.deployment)))

    @property
    def websocket_url(self) -> str:
        if self.websocket_url_override:
            return self.websocket_url_override
        host = self.endpoint.rstrip("/").replace("https://", "wss://")
        return f"{host}/openai/v1/realtime?model={self.deployment}"


@dataclass(frozen=True)
class ChatModelSettings:
    """Azure OpenAI chat-completions (text) model for the Chat, e.g. a gpt-4.1-mini deployment."""

    endpoint: str
    api_key: str
    deployment: str
    temperature: float = 0.2  # low: the same answer to the same words, every chat

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.endpoint and self.deployment)

    @property
    def url(self) -> str:
        return f"{self.endpoint.rstrip('/')}/openai/v1/chat/completions"


@dataclass(frozen=True)
class AgentSettings:
    agent_name: str
    organization_name: str
    care_team_phone: str
    emergency_number: str
    max_call_seconds: int
    reply_timeout_seconds: int
    timezone: str
    clinic: ClinicConfig
    realtime: RealtimeModelSettings
    chat: ChatModelSettings


def realtime_settings(settings: Settings) -> RealtimeModelSettings:
    return RealtimeModelSettings(
        endpoint=settings.azure_openai_endpoint,
        api_key=settings.azure_openai_api_key,
        deployment=settings.azure_openai_realtime_deployment,
        websocket_url_override=settings.azure_openai_realtime_url,
        voice=settings.realtime_voice,
        transcription_model=settings.realtime_transcription_model,
        transcription_language=settings.realtime_transcription_language,
        turn_detection=settings.realtime_turn_detection,
        vad_eagerness=settings.realtime_vad_eagerness,
        noise_reduction=settings.realtime_noise_reduction,
    )


def chat_model_settings(settings: Settings) -> ChatModelSettings:
    return ChatModelSettings(
        endpoint=settings.azure_openai_endpoint,
        api_key=settings.azure_openai_api_key,
        deployment=settings.azure_openai_chat_deployment,
    )


def clinic_timezone(settings: Settings) -> str:
    """The clock the agent speaks and reads times on: always the server's, because slots, the
    calling window and the agent's calendar are stored on it. CLINIC_TIMEZONE only names that clock
    (e.g. Asia/Kolkata); a zone that shows a different time is ignored, with a warning, since the
    agent would otherwise read out times hours away from the slot it books."""
    configured = settings.clinic_timezone.strip()
    if configured:
        if zones.is_valid(configured) and zones.same_clock_as_server(configured):
            return configured
        logger.warning(
            "CLINIC_TIMEZONE=%s does not match the server's clock; the agent uses the server's "
            "clock, where the appointment slots are kept",
            configured,
        )
    return zones.server_zone()


@lru_cache
def load_clinic_config() -> ClinicConfig:
    return load_clinic(CLINIC_FILE)


def _clinic_name() -> str:
    from app.outreach.pack import load_pack

    return load_pack().clinic_name


def agent_settings(settings: Settings | None = None) -> AgentSettings:
    settings = settings or get_settings()
    return AgentSettings(
        agent_name=settings.agent_name,
        organization_name=_clinic_name(),
        care_team_phone=settings.care_team_phone,
        emergency_number=settings.emergency_number,
        max_call_seconds=settings.max_call_seconds,
        reply_timeout_seconds=settings.agent_reply_timeout_seconds,
        timezone=clinic_timezone(settings),
        clinic=load_clinic_config(),
        realtime=realtime_settings(settings),
        chat=chat_model_settings(settings),
    )
