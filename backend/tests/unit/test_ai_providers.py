import pytest

from app.ai import providers
from app.ai.extraction_schemas import BARRIER, EXTRACTION_SCHEMAS, INTENT, SELECTION
from app.ai.prompts import build_extraction_prompt
from app.conversation.adapters.contracts import TokenUsage, estimate_tokens
from app.conversation.adapters.mock import MockDialer, MockModelClient, MockReminderSender
from app.outreach.outcome_catalog import OUTCOME_CODES


def test_providers_are_the_offline_mocks() -> None:
    assert isinstance(providers.get_model_client(), MockModelClient)
    assert isinstance(providers.get_dialer(), MockDialer)
    assert isinstance(providers.get_reminder_sender(), MockReminderSender)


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
