"""Picks mock or Azure providers from PROVIDER_MODE. The rest of the app asks here."""

from app.ai.azure_openai import AzureOpenAIModelClient
from app.ai.azure_search import AzureContentSearch
from app.ai.foundry_telephony import FoundryTelephonyDialer
from app.ai.foundry_voice_agent import FoundryVoiceAgent
from app.conversation.adapters.contracts import (
    ContentSearch,
    Dialer,
    ModelClient,
    ReminderSender,
    VoiceAgent,
)
from app.conversation.adapters.mock import (
    MockContentSearch,
    MockDialer,
    MockModelClient,
    MockReminderSender,
    MockVoiceAgent,
)
from app.core.config import get_settings


def uses_azure() -> bool:
    return get_settings().provider_mode == "azure"


def get_model_client() -> ModelClient:
    return AzureOpenAIModelClient(get_settings()) if uses_azure() else MockModelClient()


def get_dialer() -> Dialer:
    return FoundryTelephonyDialer(get_settings()) if uses_azure() else MockDialer()


def get_voice_agent() -> VoiceAgent:
    return FoundryVoiceAgent(get_settings()) if uses_azure() else MockVoiceAgent()


def get_content_search() -> ContentSearch:
    return AzureContentSearch(get_settings()) if uses_azure() else MockContentSearch()


def get_reminder_sender() -> ReminderSender | None:
    """None until an SMS or calling provider is connected for Azure mode: reminders then wait
    (they stay unsent and are counted) instead of pretending to go out."""
    return None if uses_azure() else MockReminderSender()
