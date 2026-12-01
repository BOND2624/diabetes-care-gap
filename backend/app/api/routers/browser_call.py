"""The Browser call page: the voice agent calls a campaign patient out loud, through the browser.

One WebSocket per call, at /api/v1/browser-call/ws:

  page -> {"type": "start", "token", "campaign_member_id"}
  page <- {"type": "started", "conversation_id", "max_call_seconds"} or {"type": "error", "message"}
  then audio both ways (see app/telephony/browser.py), and at the end
  page <- {"type": "ended", "transferred", "summary": {...}}

The sign-in token comes in the first message, not the URL, so it never shows in a server log.
The same people as the Chat's campaign list may use it (run campaigns), and the same rules
decide whether the patient may be called now. The call is a real conversation: it is saved as it
goes (other screens follow it live) and closed with its outcome when it ends.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.access.app_identity import AppIdentityProvider
from app.access.identity import Principal
from app.access.models import AppUser
from app.api.dependencies import DbSession
from app.conversation.live import browser_call, service
from app.core.errors import ApiError
from app.telephony.browser import BrowserMediaChannel
from app.voice_agent.config import agent_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/browser-call", tags=["browser call"])

START_TIMEOUT_SECONDS = 15
SAVE_EVERY_SECONDS = 1.0
_END = {"type": "__end__"}  # tells the writer everything has been sent


def _caller(token: object, db: Session) -> tuple[Principal | None, str | None]:
    """Who is calling, or why they may not."""
    if not isinstance(token, str) or not token:
        return None, "Sign in first."
    try:
        principal = AppIdentityProvider(db).verify(token)
    except (jwt.InvalidTokenError, ApiError):
        return None, "Your session has ended. Sign in again."
    user = db.get(AppUser, principal.user_id)
    if user is not None and user.must_change_password:
        return None, "Change your password first."
    if not principal.can("run_campaigns"):
        return None, "You do not have permission to make browser calls."
    return principal, None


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


async def _save(db: Session, call: service.LiveCall) -> None:
    """While the call runs: what has been said and decided so far, saved every second."""
    while True:
        await asyncio.sleep(SAVE_EVERY_SECONDS)
        try:
            service.sync_voice_call(db, call)
            db.commit()
        except Exception:  # never stop the call over a save; the final save tries again
            logger.exception("Saving the browser call's progress failed")
            db.rollback()


async def _refuse(websocket: WebSocket, message: str) -> None:
    await websocket.send_json({"type": "error", "message": message})
    await websocket.close(code=1008)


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
    principal, problem = _caller(start.get("token"), db)
    member_id = start.get("campaign_member_id")
    if problem is None and not (isinstance(member_id, str) and member_id):
        problem = "Choose the patient to call."
    if problem is None and not browser_call.is_available(settings):
        problem = (
            "The realtime voice model is not set up: add AZURE_OPENAI_ENDPOINT, "
            "AZURE_OPENAI_API_KEY and AZURE_OPENAI_REALTIME_DEPLOYMENT to backend/.env."
        )
    if problem is not None or principal is None:
        await _refuse(websocket, problem or "Sign in first.")
        return
    actor_id = principal.user_id

    channel = BrowserMediaChannel()
    try:
        call = service.open_voice_call(
            db, actor_id, member_id, browser_call.engine_builder(db, channel, settings)
        )
        db.commit()
    except ApiError as error:
        db.rollback()
        await _refuse(websocket, error.message)
        return
    engine = call.engine
    engine.book.db = db  # the agent's tools book real slots in this session  # type: ignore[attr-defined]
    conversation_id = call.context.conversation_id
    await websocket.send_json(
        {
            "type": "started",
            "conversation_id": conversation_id,
            "max_call_seconds": settings.max_call_seconds,
        }
    )
    reader = asyncio.create_task(_read(websocket, channel))
    writer = asyncio.create_task(_write(websocket, channel))
    saver = asyncio.create_task(_save(db, call))
    try:
        await engine.session.run()  # type: ignore[attr-defined]
    except Exception:  # the session fails safe on its own; this only guards the socket
        logger.exception("Browser call failed")
    finally:
        saver.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await saver
        await channel.outbox.put(_END)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(writer, timeout=5)
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await reader
        try:
            service.finish_voice_call(db, actor_id, call)
            db.commit()
        except Exception:
            logger.exception("Saving the browser call's outcome failed")
            db.rollback()
        with contextlib.suppress(Exception):
            await websocket.send_json(
                {
                    "type": "ended",
                    "transferred": channel.transferred,
                    "summary": browser_call.summary(
                        db, engine, settings.timezone, conversation_id  # type: ignore[arg-type]
                    ),
                }
            )
            await websocket.close()
