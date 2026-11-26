"""
The WebSocket connection to the Azure OpenAI realtime model.

`RealtimeConnection` is a tiny interface (send an event, read events), so tests can
plug in a fake model, and another vendor's realtime API could be plugged in later.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol

from websockets.asyncio.client import connect

from app.voice_agent.config import RealtimeModelSettings


class RealtimeConnectionError(Exception):
    """The realtime model could not be reached or is not configured."""


class RealtimeConnection(Protocol):
    async def send(self, event: dict) -> None: ...
    def events(self) -> AsyncIterator[dict]: ...


# A function that opens a connection: `async with connector() as model: ...`
RealtimeConnector = Callable[[], AbstractAsyncContextManager[RealtimeConnection]]


class WebSocketRealtimeConnection:
    def __init__(self, websocket) -> None:
        self._websocket = websocket

    async def send(self, event: dict) -> None:
        await self._websocket.send(json.dumps(event))

    async def events(self) -> AsyncIterator[dict]:
        async for message in self._websocket:
            yield json.loads(message)


def azure_realtime_connector(settings: RealtimeModelSettings) -> RealtimeConnector:
    @asynccontextmanager
    async def open_connection() -> AsyncIterator[RealtimeConnection]:
        if not settings.is_configured:
            raise RealtimeConnectionError(
                "Realtime model not configured. Set AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY and "
                "AZURE_OPENAI_REALTIME_DEPLOYMENT (or AZURE_OPENAI_REALTIME_URL) in .env.")
        try:
            websocket = await connect(settings.websocket_url, additional_headers={"api-key": settings.api_key},
                                      max_size=None)
        except Exception as error:
            raise RealtimeConnectionError(f"Could not connect to the realtime model: {error}") from error
        try:
            yield WebSocketRealtimeConnection(websocket)
        finally:
            await websocket.close()

    return open_connection
