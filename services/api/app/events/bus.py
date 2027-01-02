"""Real-time events for the backoffice, in a Redis Stream.

The process that publishes (the Celery worker) is not the one that serves the browsers (the API), so the
events need a shared place. A stream also keeps the latest ones, and each has an increasing id: a browser
that reconnects with the last id it saw gets what it missed.
"""
import json
from typing import Any

import redis
import redis.asyncio

from app.celery_app import BROKER_URL

STREAM_KEY = "events:backoffice"
MAX_EVENTS = 1000  # kept for browsers that reconnect; PostgreSQL is still the source of truth
KEEPALIVE_SECONDS = 15


def connect() -> redis.Redis:
    return redis.Redis.from_url(BROKER_URL, decode_responses=True)


def connect_async() -> redis.asyncio.Redis:
    # redis-py gives up on a silent socket after 5 s by default, before a blocking read is over.
    return redis.asyncio.Redis.from_url(BROKER_URL, decode_responses=True, protocol=2,
                                        socket_timeout=KEEPALIVE_SECONDS + 10)


def publish(name: str, data: dict[str, Any]) -> str:
    """Returns the id of the event."""
    with connect() as client:
        return client.xadd(STREAM_KEY, {"event": name, "data": json.dumps(data, ensure_ascii=False)},
                           maxlen=MAX_EVENTS, approximate=True)


async def newest_id(client: redis.asyncio.Redis) -> str:
    newest = await client.xrevrange(STREAM_KEY, count=1)
    return newest[0][0] if newest else "0-0"


async def read_after(client: redis.asyncio.Redis, event_id: str, wait_seconds: float) -> list[tuple[str, dict]]:
    """The events after `event_id`. Waits for one if there is none yet; empty if none came in time."""
    reply = await client.xread({STREAM_KEY: event_id}, count=100, block=max(1, int(wait_seconds * 1000)))
    return reply[0][1] if reply else []
