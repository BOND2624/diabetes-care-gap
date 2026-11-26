import pytest
from pydantic import ValidationError

from app.ai import providers
from app.ai.azure_openai import AzureOpenAIModelClient
from app.ai.azure_search import AzureContentSearch
from app.ai.extraction_schemas import BARRIER, EXTRACTION_SCHEMAS, INTENT, SELECTION
from app.ai.foundry_telephony import FoundryTelephonyDialer
from app.ai.foundry_voice_agent import FoundryVoiceAgent
from app.ai.prompts import build_extraction_prompt
from app.conversation.adapters.contracts import TokenUsage, estimate_tokens
from app.conversation.adapters.mock import MockDialer, MockModelClient, MockVoiceAgent
from app.core.config import REQUIRED_FOR_AZURE, Settings
from app.outreach.outcome_catalog import OUTCOME_CODES


def azure_settings() -> Settings:
    values = {name: "configured" for name in REQUIRED_FOR_AZURE}
    return Settings(_env_file=None, provider_mode="azure", **values)


def test_settings_mock_mode_needs_no_azure_values() -> None:
    assert Settings(_env_file=None, provider_mode="mock").provider_mode == "mock"


def test_settings_azure_mode_without_values_names_what_is_missing() -> None:
    with pytest.raises(ValidationError, match="FOUNDRY_PROJECT_ENDPOINT"):
        Settings(_env_file=None, provider_mode="azure")


def test_settings_azure_mode_with_all_values_loads() -> None:
    assert azure_settings().provider_mode == "azure"


def test_providers_mock_mode_returns_mocks(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_settings = Settings(_env_file=None, provider_mode="mock")
    monkeypatch.setattr(providers, "get_settings", lambda: mock_settings)
    assert isinstance(providers.get_model_client(), MockModelClient)
    assert isinstance(providers.get_dialer(), MockDialer)
    assert isinstance(providers.get_voice_agent(), MockVoiceAgent)


def test_providers_azure_mode_returns_azure(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = azure_settings()
    monkeypatch.setattr(providers, "get_settings", lambda: settings)
    assert isinstance(providers.get_model_client(), AzureOpenAIModelClient)
    assert isinstance(providers.get_dialer(), FoundryTelephonyDialer)
    assert isinstance(providers.get_voice_agent(), FoundryVoiceAgent)
    assert isinstance(providers.get_content_search(), AzureContentSearch)


@pytest.mark.parametrize("schema_name", list(EXTRACTION_SCHEMAS))
def test_prompt_lists_every_field(schema_name: str) -> None:
    prompt = build_extraction_prompt(schema_name)
    assert all(field in prompt for field in EXTRACTION_SCHEMAS[schema_name])
    assert "Never give medical advice" in prompt


@pytest.mark.parametrize(
    "schema_name,utterance",
    [
        (INTENT, "not now, call me later"),
        (INTENT, "mumble"),
        (BARRIER, "I have no ride"),
        (BARRIER, "no problems"),
        (SELECTION, "the second one"),
        (SELECTION, "mumble"),
    ],
)
def test_mock_answers_stay_inside_the_schema(schema_name: str, utterance: str) -> None:
    answer = MockModelClient().extract(utterance, schema_name)
    assert answer[schema_name] in EXTRACTION_SCHEMAS[schema_name][schema_name]


def test_mock_counts_tokens_per_request_and_marks_them_estimated() -> None:
    client = MockModelClient()
    assert client.usage == TokenUsage()
    client.extract("not now, call me later", INTENT)
    client.extract("the second one", SELECTION)
    assert client.usage.requests == 2
    # Each request sends its schema's instructions plus the line.
    instructions = estimate_tokens(build_extraction_prompt(INTENT)) + estimate_tokens(
        build_extraction_prompt(SELECTION)
    )
    assert client.usage.prompt_tokens >= instructions
    assert client.usage.completion_tokens > 0
    assert client.usage.estimated is True


def test_azure_client_adds_the_usage_the_service_reports() -> None:
    client = AzureOpenAIModelClient(azure_settings())
    client.record_usage({"prompt_tokens": 120, "completion_tokens": 7, "total_tokens": 127})
    client.record_usage({"prompt_tokens": 95, "completion_tokens": 5})
    assert client.usage == TokenUsage(
        prompt_tokens=215, completion_tokens=12, requests=2, estimated=False
    )


def test_a_response_without_usage_counts_the_request_but_invents_no_tokens() -> None:
    client = AzureOpenAIModelClient(azure_settings())
    client.record_usage(None)
    assert client.usage == TokenUsage(requests=1)


def test_one_estimated_request_marks_the_whole_call_estimated() -> None:
    usage = TokenUsage()
    usage.add(100, 5)
    usage.add(10, 1, estimated=True)
    usage.add(100, 5)
    assert usage.estimated is True and usage.prompt_tokens == 210


def test_every_barrier_answer_has_an_outcome_code() -> None:
    codes = {code for code, *_ in OUTCOME_CODES}
    answers = set(EXTRACTION_SCHEMAS[BARRIER]["barrier"]) - {"none"}
    assert {f"BARRIER_{answer.upper()}" for answer in answers} <= codes


def test_azure_mode_no_longer_needs_speech_or_communication_values() -> None:
    assert not [name for name in REQUIRED_FOR_AZURE if "speech" in name or "communication" in name]


def test_mock_voice_agent_records_a_transfer() -> None:
    voice_agent = MockVoiceAgent()
    voice_agent.transfer_to_person("call-1", "nurse")
    assert voice_agent.transfers == [("call-1", "nurse")]
