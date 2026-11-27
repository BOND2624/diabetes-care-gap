"""The Browser call page: talk to the voice agent out loud, as a test patient (nothing is saved).

One WebSocket per call, at /api/v1/browser-call/ws:

  page -> {"type": "start", "token", "first_name", "date_of_birth" (YYYY-MM-DD), "care_gap_code"}
  page <- {"type": "started"} or {"type": "error", "message"}
  then audio both ways (see app/telephony/browser.py), and at the end
  page <- {"type": "ended", "transferred", "summary": {...}}

The sign-in token comes in the first message, not the URL, so it never shows in a server log.
The same people as the Chat may use it (run campaigns).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import date

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.access.app_identity import AppIdentityProvider
from app.access.models import AppUser
from app.api.dependencies import DbSession
from app.conversation.live import browser_call
from app.conversation.live.browser_call import TestPatient
from app.conversation.live.realtime_engine import CARE_GAP_BY_CODE
from app.core.database import utc_now
from app.core.errors import ApiError
from app.telephony.browser import BrowserMediaChannel
from app.voice_agent.config import agent_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/browser-call", tags=["browser call"])

START_TIMEOUT_SECONDS = 15
_END = {"type": "__end__"}  # tells the writer everything has been sent


def _refusal(token: object, db: Session) -> str | None:
    """Why this person may not make a test call (None: they may)."""
    if not isinstance(token, str) or not token:
        return "Sign in first."
    try:
        principal = AppIdentityProvider(db).verify(token)
    except (jwt.InvalidTokenError, ApiError):
        return "Your session has ended. Sign in again."
    user = db.get(AppUser, principal.user_id)
    if user is not None and user.must_change_password:
        return "Change your password first."
    if not principal.can("run_campaigns"):
        return "You do not have permission to make test calls."
    return None


def _test_patient(start: dict) -> tuple[TestPatient | None, str | None]:
    first_name = str(start.get("first_name") or "").strip()
    if not first_name or len(first_name) > 40:
        return None, "Enter the test patient's first name."
    try:
        born = date.fromisoformat(str(start.get("date_of_birth") or ""))
    except ValueError:
        return None, "Enter the test patient's date of birth."
    if not date(1900, 1, 1) <= born < utc_now().date():
        return None, "The date of birth must be in the past."
    code = str(start.get("care_gap_code") or "")
    if code not in CARE_GAP_BY_CODE:
        return None, "Choose the care item the call is about."
    return TestPatient(first_name, born, code), None


async def _read(websocket: WebSocket, channel: BrowserMediaChannel) -> None:
    """The page's microphone audio and hang-up, onto the line."""
    try:
        while True:
            await channel.from_browser(await websocket.receive_json())
    except (WebSocketDisconnect, RuntimeError, ValueError):
        await channel.close()


async def _write(websocket: WebSocket, channel: BrowserMediaChannel) -> None:
    """Everything the agent does, to the page, in order."""
    while (message := await channel.outbox.get()) is not _END:
        await websocket.send_json(message)


@router.websocket("/ws")
async def browser_call_socket(websocket: WebSocket, db: DbSession) -> None:
    await websocket.accept()
    try:
        start = await asyncio.wait_for(websocket.receive_json(), timeout=START_TIMEOUT_SECONDS)
    except (TimeoutError, WebSocketDisconnect, ValueError):
        with contextlib.suppress(Exception):
            await websocket.close(code=1008)
        return
    settings = agent_settings()
    patient, problem = _test_patient(start)
    problem = _refusal(start.get("token"), db) or problem
    if problem is None and not browser_call.is_available(settings):
        problem = (
            "The realtime voice model is not set up: add AZURE_OPENAI_ENDPOINT, "
            "AZURE_OPENAI_API_KEY and AZURE_OPENAI_REALTIME_DEPLOYMENT to backend/.env."
        )
    if problem is not None or patient is None:
        await websocket.send_json({"type": "error", "message": problem})
        await websocket.close(code=1008)
        return

    channel = BrowserMediaChannel()
    call = browser_call.build_call(patient, channel, settings)
    await websocket.send_json({"type": "started", "max_call_seconds": settings.max_call_seconds})
    reader = asyncio.create_task(_read(websocket, channel))
    writer = asyncio.create_task(_write(websocket, channel))
    try:
        await call.session.run()
    except Exception:  # the session fails safe on its own; this only guards the socket
        logger.exception("Browser call failed")
    finally:
        await channel.outbox.put(_END)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(writer, timeout=5)
        reader.cancel()
        with contextlib.suppress(Exception):
            await websocket.send_json(
                {
                    "type": "ended",
                    "transferred": channel.transferred,
                    "summary": browser_call.summary(call),
                }
            )
            await websocket.close()
