"""The providers the outreach batch calls use. The rest of the app asks here.

Batch calls are simulated: a mock dialer answers, the approved-script orchestrator talks, and a
mock model reads the patient's answers. The real AI agent is the realtime voice agent
(app/voice_agent), which the Chat screen uses when its Azure OpenAI values are set.
"""

from app.conversation.adapters.contracts import Dialer, ModelClient, ReminderSender
from app.conversation.adapters.mock import MockDialer, MockModelClient, MockReminderSender


def get_model_client() -> ModelClient:
    return MockModelClient()


def get_dialer() -> Dialer:
    return MockDialer()


def get_reminder_sender() -> ReminderSender:
    return MockReminderSender()
