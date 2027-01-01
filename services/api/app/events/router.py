"""GET /events/stream: pushes backoffice events to the browser with Server-Sent Events (SSE).

Each event has its own name (`rfp_ticket_created`), so new kinds can share this stream. No model or agent is
called here: see docs/real-time/SSE_NOTIFICATIONS.md.
"""
import logging
import re
import time
from typing import Annotated, AsyncIterator

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError

from app.auth.security import decode_token, get_current_user, oauth2_scheme
from app.events import bus

logger = logging.getLogger("nexova_api.events")

router = APIRouter(prefix="/events", tags=["events"], dependencies=[Depends(get_current_user)])

HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",  # nginx would otherwise hold the events back
}
EVENT_ID = re.compile(r"\d+-\d+")


def frame(event_id: str, name: str, data: str) -> str:
    return f"id: {event_id}\nevent: {name}\ndata: {data}\n\n"


async def _frames(client, last_id: str, expires_at: float) -> AsyncIterator[str]:
    try:
        # Tells the browser where it starts, so it can resume even if it drops before the first event.
        yield f": connected\nid: {last_id}\n\n"
        # The token is only checked when the stream opens, so the stream must not outlive it.
        while (remaining := expires_at - time.time()) > 0:
            events = await bus.read_after(client, last_id, min(bus.KEEPALIVE_SECONDS, remaining))
            if not events:
                yield ": keepalive\n\n"
            for last_id, event in events:
                yield frame(last_id, event["event"], event["data"])
    except RedisError:
        logger.exception("event stream closed: Redis failed")  # the browser reconnects and resumes
    finally:
        with anyio.CancelScope(shield=True):  # also when the browser left, which cancels this generator
            await client.aclose()


@router.get("/stream")
async def stream(token: Annotated[str, Depends(oauth2_scheme)],
                 last_event_id: Annotated[str | None, Header()] = None) -> StreamingResponse:
    """Events from now on or, with `Last-Event-ID`, from that one on."""
    client = bus.connect_async()
    try:
        newest = await bus.newest_id(client)
    except RedisError as exc:
        await client.aclose()
        logger.exception("event stream refused: Redis is not reachable")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Live notifications are not available.") from exc
    start = last_event_id if last_event_id and EVENT_ID.fullmatch(last_event_id) else newest
    return StreamingResponse(_frames(client, start, decode_token(token)["exp"]), media_type="text/event-stream",
                             headers=HEADERS)
