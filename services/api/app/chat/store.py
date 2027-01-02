"""Conversations in Redis, so that one survives an API restart. Blocking calls: run them in a thread."""
import redis

from app.celery_app import BROKER_URL
from app.chat.schemas import Conversation

KEEP_SECONDS = 30 * 24 * 3600


def connect() -> redis.Redis:
    return redis.Redis.from_url(BROKER_URL, decode_responses=True)


def _key(session_id: str) -> str:
    return f"chat:session:{session_id}"


def save(session_id: str, data: str) -> None:
    with connect() as client:
        client.set(_key(session_id), data, ex=KEEP_SECONDS)


def load(session_id: str) -> Conversation | None:
    with connect() as client:
        data = client.get(_key(session_id))
    return Conversation.model_validate_json(data) if data else None
