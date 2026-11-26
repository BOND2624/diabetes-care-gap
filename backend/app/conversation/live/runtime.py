"""One background event loop for live realtime-agent sessions.

The realtime agent keeps a WebSocket open to the model for the whole conversation, across many
HTTP requests, so it needs an event loop that outlives each request. Requests hand their work to
this loop and wait for the result. The database session of the waiting request is used by the
agent's tools meanwhile; the request thread is blocked, so the session is never used by two
threads at once.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Coroutine
from typing import Any

_loop: asyncio.AbstractEventLoop | None = None
_lock = threading.Lock()


def _get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _lock:
        if _loop is None or _loop.is_closed():
            loop = asyncio.new_event_loop()
            thread = threading.Thread(target=loop.run_forever, name="live-calls", daemon=True)
            thread.start()
            _loop = loop
        return _loop


def run[T](coroutine: Coroutine[Any, Any, T], timeout: float | None = None) -> T:
    """Runs `coroutine` on the live-call loop and waits for its result."""
    return asyncio.run_coroutine_threadsafe(coroutine, _get_loop()).result(timeout)
