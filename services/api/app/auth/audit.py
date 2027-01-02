"""Security events (OWASP A09): one JSON line each, in the `nexova_api.security` logger.

Only ids and addresses are written. Never an email, a password or a token: what somebody typed in a failed login
may be another person's address, or a password in the wrong field.
"""
import json
import logging

from fastapi import Request

logger = logging.getLogger("nexova_api.security")
if not logger.handlers:  # uvicorn only configures its own loggers, and INFO would be lost
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)


def client_ip(request: Request | None) -> str:
    """Behind a proxy, uvicorn has already replaced it (FORWARDED_ALLOW_IPS says which proxy to believe)."""
    return request.client.host if request and request.client else "unknown"


def security_event(name: str, request: Request | None = None, *, level: int = logging.WARNING, **fields) -> None:
    entry = {"event": name, "ip": client_ip(request), **fields}
    if request:
        entry |= {"method": request.method, "path": request.url.path}
    logger.log(level, json.dumps(entry, default=str))
