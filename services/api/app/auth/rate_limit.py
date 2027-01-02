"""Limits for the routes that anybody can call (OWASP A04 and A07).

Kept in memory: the API runs as one process. With several, each would count on its own.
"""
import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from app.auth.audit import client_ip, security_event

MAX_KEYS = 10_000


class RateLimiter:
    """At most `limit` hits per key in the last `window` seconds."""

    def __init__(self, name: str, limit: int, window: int):
        self.name, self.limit, self.window = name, limit, window
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        hits = self._hits.get(key) or deque()
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        return hits

    def check(self, key: str, request: Request) -> None:
        """429 if the key has used up its hits."""
        now = time.monotonic()
        with self._lock:
            hits = self._recent(key, now)
            if len(hits) < self.limit:
                return
            retry_after = int(self.window - (now - hits[0])) + 1
        security_event("rate_limited", request, limit=self.name)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later.",
                            headers={"Retry-After": str(retry_after)})

    def hit(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) >= MAX_KEYS:  # somebody is inventing keys: drop the ones that expired
                self._hits = {k: h for k in list(self._hits) if (h := self._recent(k, now))}
            hits = self._recent(key, now)
            hits.append(now)
            self._hits[key] = hits

    def forget(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# Failed logins only. Per account and address, so a stranger can't lock somebody else out; the second one stops
# an address that tries one password on many accounts.
login_account = RateLimiter("login_account", limit=5, window=15 * 60)
login_address = RateLimiter("login_address", limit=30, window=15 * 60)
# Each call sends an email, hashes a password or creates a row.
password_reset = RateLimiter("password_reset", limit=5, window=15 * 60)
registration = RateLimiter("registration", limit=10, window=60 * 60)
# The browser sends a batch every few seconds, and an office shares one address.
telemetry = RateLimiter("telemetry", limit=300, window=60)

ALL = (login_account, login_address, password_reset, registration, telemetry)


def limited(limiter: RateLimiter):
    """Dependency: every call from an address counts."""
    def dependency(request: Request) -> None:
        key = client_ip(request)
        limiter.check(key, request)
        limiter.hit(key)
    return dependency
