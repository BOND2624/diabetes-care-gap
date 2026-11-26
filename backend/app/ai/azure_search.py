"""Azure AI Search behind the ContentSearch contract. Approved content only."""

from app.core.config import Settings


class AzureContentSearch:
    def __init__(self, settings: Settings) -> None:
        self._endpoint = settings.azure_search_endpoint
        self._api_key = settings.azure_search_api_key
        self._index = settings.azure_search_index

    def find_approved(self, query: str) -> list[str]:
        raise NotImplementedError("Connect once the Azure AI Search endpoint is available")
