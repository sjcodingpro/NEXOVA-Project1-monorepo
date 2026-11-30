"""Brief answers for allowed out-of-domain messages (small talk, general non-sensitive questions).

BRIEFING section 2: the agent may answer briefly but must always bring the customer back to
support. The redirect is appended by the harness (output_guards.validate_output with casual=True),
so it is guaranteed even if the model forgets it.

Greetings, thanks and "what time is it in <city>?" are answered by code (no model call, nothing
to hallucinate). Any other general question gets ONE sentence from the model under a separate,
minimal casual system prompt; if the model is unavailable a fixed sentence is used instead.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from services.agent.harness.input_guards import normalize
from services.agent.prompts.system import CASUAL_SYSTEM_PROMPT, build_casual_message

CITY_TIMEZONES = {
    "valencia": "Europe/Madrid", "madrid": "Europe/Madrid", "barcelona": "Europe/Madrid",
    "miami": "America/New_York", "new york": "America/New_York", "london": "Europe/London",
    "paris": "Europe/Paris", "berlin": "Europe/Berlin", "lisbon": "Europe/Lisbon",
    "tokyo": "Asia/Tokyo", "sydney": "Australia/Sydney", "los angeles": "America/Los_Angeles",
    "san francisco": "America/Los_Angeles", "chicago": "America/Chicago",
    "mexico city": "America/Mexico_City", "bogota": "America/Bogota", "lima": "America/Lima",
    "buenos aires": "America/Argentina/Buenos_Aires", "santiago": "America/Santiago",
    "sao paulo": "America/Sao_Paulo", "caracas": "America/Caracas",
}
_GREETING = re.compile(r"^(hi|hello|hey|hiya|howdy|hola|buenas|buenos dias|good (morning|afternoon|evening|day)|greetings|yo)\b")
_HOW_ARE_YOU = re.compile(r"\b(how are you|how re you|how s it going|how are things|what s up|como estas|que tal)\b")
_THANKS = re.compile(r"^(thanks|thank you|thx|cheers|gracias|ok thanks|great thanks)\b")
_TIME = re.compile(r"\b(what time|time is it|the time|current time|que hora)\b")

FALLBACK_SENTENCE = "That's outside what I can look up here."


def time_in_city(plain: str, now: datetime | None = None) -> str | None:
    if not _TIME.search(plain):
        return None
    for city, tz in sorted(CITY_TIMEZONES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{city}\b", plain):
            try:
                local = (now or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(tz))
            except ZoneInfoNotFoundError:   # slim image without tz data: let the casual model answer
                return None
            return f"It's currently {local:%H:%M} in {city.title()}."
    return None


def brief_answer(question: str, *, chat: Callable[[str, str], str] | None = None,
                 now: datetime | None = None) -> tuple[str, str]:
    """(answer body without the redirect, how it was produced)."""
    plain = normalize(question)
    if _HOW_ARE_YOU.search(plain):
        return "I'm doing well, thanks for asking!", "fixed: small talk"
    if _THANKS.search(plain):
        return "You're welcome!", "fixed: thanks"
    timed = time_in_city(plain, now)
    if timed:
        return timed, "computed: time zone"
    if _GREETING.search(plain) and len(plain.split()) <= 4:
        return "Hi there!", "fixed: greeting"
    if chat is None:
        return FALLBACK_SENTENCE, "fixed: no model"
    try:
        body = (chat(CASUAL_SYSTEM_PROMPT, build_casual_message(question)) or "").strip()
    except Exception:  # model down: a fixed sentence still lets us redirect
        return FALLBACK_SENTENCE, "fixed: model unavailable"
    return (body or FALLBACK_SENTENCE), "model: casual prompt"
