"""Azure OpenAI behind the ModelClient contract."""

from collections.abc import Mapping

from app.ai.prompts import build_extraction_prompt
from app.conversation.adapters.contracts import TokenUsage
from app.core.config import Settings


class AzureOpenAIModelClient:
    def __init__(self, settings: Settings) -> None:
        self._endpoint = settings.azure_openai_endpoint
        self._api_key = settings.azure_openai_api_key
        self._deployment = settings.azure_openai_deployment
        self._api_version = settings.azure_openai_api_version
        self.usage = TokenUsage()

    def extract(self, utterance: str, schema_name: str) -> dict[str, str]:
        build_extraction_prompt(schema_name)
        # When the request is written: send the prompt, then pass the response's "usage" block
        # to record_usage before returning the parsed answer.
        raise NotImplementedError("Connect once the Azure OpenAI endpoint is available")

    def record_usage(self, usage: Mapping[str, object] | None) -> None:
        """Adds the counts Azure OpenAI reports for one request (the response's `usage`).

        A response without them is still counted as a request, with no tokens, so a missing
        block shows up as a gap rather than as an invented number.
        """
        usage = usage or {}
        self.usage.add(
            int(usage.get("prompt_tokens") or 0),  # type: ignore[call-overload]
            int(usage.get("completion_tokens") or 0),  # type: ignore[call-overload]
        )
