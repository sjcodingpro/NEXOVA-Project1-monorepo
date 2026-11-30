"""Classify the user's reply to a pending memory proposal: approve / reject / edit / unclear.

Ticket MEM-092: the decision "can't be a fuzzy interpretation of the next message". This is a
small explicit classifier, not `"yes" in message`:

1. Split the message into its FIRST clause (the answer to the proposal) and the REMAINDER (a
   question asked in the same breath: "yes. what's the status of ticket 12?").
2. Score the first clause against three cue sets (approve / reject / edit), in English (the
   base language) and Spanish (Nexova's Valencia office).
3. Decide with a confidence. A label below CONFIDENCE_THRESHOLD, or conflicting cues, is
   `unclear`, and unclear is discarded: approval is never assumed from silence or ambiguity.

What counts as confident approval:
    "yes" / "sure" / "ok" alone (first clause of at most 4 words)       0.90
    an explicit save verb: "remember that", "save it", "go ahead"      0.95
    "yes" followed by unrelated content ("yes the ticket is urgent")   0.40 -> unclear
Edits must carry the replacement: "yes, but make it 36 hours", "remember it as: ...".
"""
from __future__ import annotations

import re
import unicodedata

from services.agent.memory.schemas import Decision, MemoryProposal

CONFIDENCE_THRESHOLD = 0.75

_YES = r"(yes|yeah|yep|yup|sure|ok|okay|correct|right|exactly|absolutely|of course|definitely|please|si|claro|vale|dale|correcto|por supuesto)"
_SAVE_VERB = (r"(remember|save|store|keep|note|log|add) (it|that|this)( one)?( for next time| please)?"
              r"|go ahead|do it|please do|sounds good|that's right|thats right|approved?|confirm(ed)?"
              r"|recuerdalo|guardalo|apuntalo|adelante|hazlo")
_NO = r"(no|nope|nah|negative|not now|never mind|nevermind|skip( it)?|cancel|no thanks|no gracias|mejor no)"
_DONT_SAVE = (r"(don'?t|do not|no need to|no need|please don'?t|dont) (remember|save|store|keep|note|log)"
              r"|forget (it|that|about it)|not worth (remembering|saving)|no lo (guardes|recuerdes|apuntes)|olvidalo")
_EDIT_MARKER = (r"(?:but|except|only)?\s*(?:make it|change it to|change that to|it should be|it's actually|its actually|"
                r"save it as|remember it as|store it as|correction:|edit:|instead:|pero (?:pon|cambia(?:lo)? a|que sea))\s*:?\s*")

_FIRST_CLAUSE = re.compile(r"^(.*?)(?:[.!?;\n]+\s+|,\s*(?:and |also |plus |y |ademas )|\s+(?:and also|also|plus|ademas)\s+)(.+)$", re.S)
_DURATION = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(hours?|hrs?|h|days?|business days?|minutes?|mins?|weeks?|horas?|dias?)\b", re.I)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


_LEADING_CUE = re.compile(rf"^\s*((?:{_YES}|{_NO})(?:\s+(?:please|thanks|thank you|gracias))?)\s*[,!.:;-]+\s*(?:but\s+|and\s+|pero\s+)?(.+)$", re.I | re.S)
_ABSORB = re.compile(rf"^((?:{_SAVE_VERB})|(?:(?:{_DONT_SAVE})(?: (?:it|that|this))?)|thanks?|thank you|please|gracias|for next time|"
                     rf"that's all|thats all|that's it|perfect|great|good)[\s.!]*$", re.I)
# "yes... actually no", "ok wait", "sure, never mind": the second thought cancels the first.
_SECOND_THOUGHT = re.compile(r"^(actually|wait|hmm+|hold on|on second thought|scratch that|never ?mind|no\b|nope|mejor no|espera)", re.I)


def split_first_clause(message: str) -> tuple[str, str]:
    message = message.strip()
    lead = _LEADING_CUE.match(_plain(message))
    if lead:                                  # "no, but tell me about ticket 5" -> ("no", "tell me about ticket 5")
        cut = len(message) - len(lead.group(len(lead.groups())))
        return message[:cut].rstrip(" ,!.:;-"), message[cut:].strip()
    m = _FIRST_CLAUSE.match(message)
    return (m.group(1).strip(), m.group(2).strip()) if m else (message, "")


def _apply_edit(original: str, replacement: str) -> str | None:
    """'make it 36 hours' on 'resolve in 24 hours' -> substitute the duration. A full sentence of
    4+ words replaces the fact. Anything else is too vague to write: None (-> unclear)."""
    replacement = replacement.strip().strip("\"'").rstrip(".")
    dur_new = _DURATION.fullmatch(replacement) or _DURATION.match(replacement)
    if dur_new and len(replacement.split()) <= 3:
        olds = list(_DURATION.finditer(original))
        if len(olds) >= 1:
            first = olds[0]
            return original[:first.start()] + dur_new.group(0) + original[first.end():]
        return None
    if len(replacement.split()) >= 4:
        return replacement[0].upper() + replacement[1:] + ("" if replacement.endswith(".") else ".")
    return None


def classify(message: str, proposal: MemoryProposal) -> Decision:
    raw = (message or "").strip()
    if not raw:
        return Decision(label="unclear", confidence=0.0, evidence="empty message")
    # ------------------------------------------------------------------ edit
    # Checked on the whole message first: "yes, but make it 36 hours" is ONE answer, not yes + question.
    edit = re.search(_EDIT_MARKER + r"(.+)$", raw, re.I)
    if edit and (re.match(rf"^{_YES}\b", _plain(raw)) or re.search(r"\b(make it|change it|remember it as|save it as|store it as|edit:|correction:|instead:)", _plain(raw))):
        replacement, remainder = split_first_clause(edit.group(1))
        if not remainder or not re.search(r"\d", replacement):
            replacement, remainder = edit.group(1), ""
        edited = _apply_edit(proposal.fact, replacement)
        if edited:
            return Decision(label="edit", confidence=0.85, edited_fact=edited, remainder=remainder,
                            evidence=f"edit marker: {edit.group(0).strip()!r}")
        return Decision(label="unclear", confidence=0.4, remainder=raw,
                        evidence="edit requested but the new value is too vague to write")

    first_raw, remainder = split_first_clause(raw)
    # "yes, remember that" / "nope, thanks" / "sí, guárdalo": the tail is still part of the answer.
    if remainder and _ABSORB.match(_plain(remainder)):
        first_raw, remainder = f"{first_raw} {remainder}", ""
    first = _plain(first_raw)
    words = re.findall(r"[a-z']+", first)
    if remainder and _SECOND_THOUGHT.match(_plain(remainder)):
        return Decision(label="unclear", confidence=0.2, remainder="", evidence="answer changed mid-message")

    no_start = re.match(rf"^{_NO}\b", first)
    dont_save = re.search(rf"\b({_DONT_SAVE})\b", first)
    # "don't save that" contains "save that": the negated verb must not count as approval.
    save_verb = re.search(rf"\b({_SAVE_VERB})\b", first[:dont_save.start()] + first[dont_save.end():] if dont_save else first)
    yes_start = re.match(rf"^{_YES}\b", first)

    # Conflicting signals ("yes... actually no", "ok don't save it") are never resolved in favour of writing.
    if (yes_start or save_verb) and (no_start or dont_save):
        if dont_save and not save_verb:            # "ok, don't save it": clearly a no
            return Decision(label="reject", confidence=0.85, remainder=remainder, evidence=f"{dont_save.group(0)!r}")
        return Decision(label="unclear", confidence=0.3, remainder=raw, evidence="conflicting yes/no cues")

    # ------------------------------------------------------------------ reject
    if dont_save:
        return Decision(label="reject", confidence=0.95, remainder=remainder, evidence=f"{dont_save.group(0)!r}")
    if no_start:
        conf = 0.9 if len(words) <= 4 else 0.6
        if conf >= CONFIDENCE_THRESHOLD:
            return Decision(label="reject", confidence=conf, remainder=remainder, evidence=f"{no_start.group(0)!r}")
        return Decision(label="unclear", confidence=conf, remainder=raw, evidence="'no' followed by unrelated content")

    # ----------------------------------------------------------------- approve
    if save_verb:
        return Decision(label="approve", confidence=0.95, remainder=remainder, evidence=f"{save_verb.group(0)!r}")
    if yes_start:
        conf = 0.9 if len(words) <= 4 else 0.4
        if conf >= CONFIDENCE_THRESHOLD:
            return Decision(label="approve", confidence=conf, remainder=remainder, evidence=f"{yes_start.group(0)!r}")
        return Decision(label="unclear", confidence=conf, remainder=raw, evidence="'yes' followed by unrelated content")

    # ------------------------------------------------------- no decision at all
    return Decision(label="unclear", confidence=0.0, remainder=raw, evidence="no approve/reject/edit cue: topic change")
