"""The support chat: POST /chat/sessions opens a conversation and WS /ws/chat/{session_id} carries it.

Design and event contract: docs/real-time-communication/WEBSOCKET_CHAT.md.
"""
import asyncio
import json
import logging
import re
import time
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import ValidationError
from redis.exceptions import RedisError

import app.agent.router  # noqa: F401  (puts the repo root on the path, for services.agent)
from app.auth.security import decode_token, get_current_user, user_from_token
from app.chat.schemas import MAX_TEXT, ChatSession, InterruptRequested, UserMessage, event
from app.chat.service import LiveChat, chats

logger = logging.getLogger("nexova_api.chat")

router = APIRouter(tags=["chat"])

AUTH_TIMEOUT_SECONDS = 10
KEEPALIVE_SECONDS = 15
MAX_FRAME_CHARS = 10_000

# Close codes the browser can tell apart.
SIGNED_OUT, NOT_FOUND, TRY_AGAIN = 4401, 4404, 1013


class _HideTokens(logging.Filter):
    """uvicorn logs the URL of each WebSocket, and ours may carry a session token."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(r"(token=)[^&\s]+", r"\1***", a) if isinstance(a, str) else a
                                for a in record.args)
        return True


for _name in ("uvicorn.error", "uvicorn.access"):
    logging.getLogger(_name).addFilter(_HideTokens())


def _may_read(chat: LiveChat, user: dict) -> bool:
    return chat.session.user_id == str(user["id"]) or user.get("role") == "admin"  # a supervisor


@router.post("/chat/sessions", response_model=ChatSession, status_code=status.HTTP_201_CREATED)
async def create_session(user: dict = Depends(get_current_user)):
    try:
        return await chats.create(str(user["id"]))
    except RedisError as exc:
        logger.exception("could not create a chat session")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The chat is not available right now.") from exc


@router.post("/chat/sessions/{session_id}/close", status_code=status.HTTP_204_NO_CONTENT)
async def close_session(session_id: str, user: dict = Depends(get_current_user)) -> None:
    chat = await chats.open(session_id)
    if chat is None or chat.session.user_id != str(user["id"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    await chats.close(chat)


def _user(token: str | None) -> dict | None:
    """The same check as every other route."""
    try:
        return user_from_token(token)
    except HTTPException:
        return None


async def _token_from_first_frame(ws: WebSocket) -> str | None:
    try:
        frame = json.loads(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_SECONDS))
        return frame["data"]["token"] if frame["event"] == "authenticate" else None
    except (asyncio.TimeoutError, ValueError, KeyError, TypeError):
        return None


@router.websocket("/ws/chat/{session_id}")
async def chat_socket(ws: WebSocket, session_id: str, token: str | None = None) -> None:
    """The token comes in `?token=` or, to keep it out of logs, in a first `authenticate` frame."""
    try:
        if token is None:
            await ws.accept()
            token = await _token_from_first_frame(ws)
            user = await asyncio.to_thread(_user, token if isinstance(token, str) else None)
        else:
            user = await asyncio.to_thread(_user, token)
            if user:
                await ws.accept()
        if user is None:
            await ws.close(SIGNED_OUT, "Log in again.")
            return
        try:
            chat = await chats.open(session_id)
        except RedisError:
            logger.exception("could not load chat %s", session_id)
            await ws.close(TRY_AGAIN)
            return
        if chat is None or not _may_read(chat, user):
            await ws.close(NOT_FOUND, "Conversation not found.")
            return
    except (WebSocketDisconnect, RuntimeError):  # it left while we were checking
        return

    queue = chats.join(chat)
    sender = asyncio.create_task(_send(ws, queue, session_id))
    receiver = asyncio.create_task(_receive(ws, queue, chat, str(user["id"])))
    try:
        # The token is only checked at the start, so the connection must not outlive it.
        done, _ = await asyncio.wait({sender, receiver}, timeout=decode_token(token)["exp"] - time.time(),
                                     return_when=asyncio.FIRST_COMPLETED)
        if not done:
            await ws.close(SIGNED_OUT, "Log in again.")
    finally:
        sender.cancel()
        receiver.cancel()
        with anyio.CancelScope(shield=True):  # if this connection is cancelled too, it must still leave the chat
            for result in await asyncio.gather(sender, receiver, return_exceptions=True):
                if isinstance(result, Exception) and not isinstance(result, (WebSocketDisconnect, RuntimeError)):
                    logger.error("chat %s: connection failed", session_id, exc_info=result)
            await chats.leave(chat, queue)


async def _send(ws: WebSocket, queue: asyncio.Queue, session_id: str) -> None:
    while True:
        try:
            frame = await asyncio.wait_for(queue.get(), KEEPALIVE_SECONDS)
        except asyncio.TimeoutError:
            frame = event("keepalive", session_id)
        if frame is None:  # too slow: see bus.py
            await ws.close(TRY_AGAIN)
            return
        await ws.send_json(frame)


async def _receive(ws: WebSocket, queue: asyncio.Queue, chat: LiveChat, user_id: str) -> None:
    session_id = chat.session.session_id
    while True:
        problem = await _handle(await ws.receive_text(), chat, user_id)
        if problem and not queue.full():
            queue.put_nowait(event("error", session_id, message=problem))  # only to this connection


async def _handle(raw: str, chat: LiveChat, user_id: str) -> str | None:
    """Apply one frame from the browser. Returns what is wrong with it, if anything."""
    try:
        frame = json.loads(raw) if len(raw) <= MAX_FRAME_CHARS else None
        if frame["event"] == "user_message":
            data = UserMessage.model_validate(frame["data"])
            text, required = data.text.strip(), True
        elif frame["event"] == "interrupt_requested":
            data = InterruptRequested.model_validate(frame["data"])
            text, required = data.new_input.strip(), False
        else:
            return "Unknown event."
    except (ValueError, KeyError, TypeError) as exc:
        return f"Messages can have up to {MAX_TEXT} characters." if isinstance(exc, ValidationError) else "Invalid message."
    if data.session_id != chat.session.session_id:
        return "This connection belongs to another conversation."
    if chat.session.user_id != user_id:
        return "You can read this conversation but not write in it."
    if chat.session.status == "closed":
        return "This conversation is closed."
    if required and not text:
        return "The message is empty."
    await chats.send(chat, text)
    return None
