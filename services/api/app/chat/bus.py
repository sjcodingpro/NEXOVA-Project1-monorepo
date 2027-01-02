"""One in-memory channel per chat session: whoever produces events doesn't know who is listening.

Enough while the API is a single process, like the conversations it carries (see service.py).
"""
import asyncio
from collections import defaultdict
from typing import Any

MAX_WAITING = 2000


class Bus:
    def __init__(self) -> None:
        self._channels: dict[str, set[asyncio.Queue]] = defaultdict(set)

    def subscribe(self, channel: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(MAX_WAITING)
        self._channels[channel].add(queue)
        return queue

    def unsubscribe(self, channel: str, queue: asyncio.Queue) -> None:
        self._channels[channel].discard(queue)
        if not self._channels[channel]:
            del self._channels[channel]

    def publish(self, channel: str, event: dict[str, Any]) -> None:
        for queue in list(self._channels.get(channel, ())):
            if queue.full():  # a browser that stopped reading: None makes it reconnect and load the history
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
                self.unsubscribe(channel, queue)
            else:
                queue.put_nowait(event)

    def has_subscribers(self, channel: str) -> bool:
        return channel in self._channels
