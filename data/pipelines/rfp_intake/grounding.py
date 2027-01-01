"""Deterministic check behind "never invent": a figure the source doesn't contain is not kept."""
from __future__ import annotations

import re
import unicodedata

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# "one"/"uno" are left out: they are usually not quantities ("one of our offices").
_WORDS = {
    2: "two dos", 3: "three tres", 4: "four cuatro", 5: "five cinco", 6: "six seis", 7: "seven siete",
    8: "eight ocho", 9: "nine nueve", 10: "ten diez", 11: "eleven once", 12: "twelve doce dozen docena",
    13: "thirteen trece", 14: "fourteen catorce", 15: "fifteen quince", 16: "sixteen dieciseis",
    17: "seventeen diecisiete", 18: "eighteen dieciocho", 19: "nineteen diecinueve", 20: "twenty veinte",
    30: "thirty treinta", 40: "forty cuarenta", 50: "fifty cincuenta", 60: "sixty sesenta",
    70: "seventy setenta", 80: "eighty ochenta", 90: "ninety noventa", 100: "hundred cien ciento",
}
_WORD_TO_NUMBER = {w: str(n) for n, words in _WORDS.items() for w in words.split()}
_SPANISH_ONLY = {"once"}  # also an English adverb: counted in sources, never held against an output


def fold(text: str) -> str:
    """Lowercase without accents, single spaces."""
    text = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).lower().split())


def _normalise(number: str) -> str:
    number = re.sub(r"[.,](?=\d{3}(?:\D|$))", "", number).replace(",", ".")
    whole, _, decimals = number.partition(".")
    whole, decimals = whole.lstrip("0") or "0", decimals.rstrip("0")
    return f"{whole}.{decimals}" if decimals else whole


def numbers_in(text: str, *, source: bool = False) -> set[str]:
    found = {_normalise(m) for m in _NUMBER.findall(text)}
    for word in re.findall(r"[a-z]+", fold(text)):
        if word in _WORD_TO_NUMBER and (source or word not in _SPANISH_ONLY):
            found.add(_WORD_TO_NUMBER[word])
    return found


def unsupported_numbers(text: str, source: str) -> set[str]:
    """Figures in `text` that `source` doesn't contain."""
    return numbers_in(text) - numbers_in(source, source=True)


def appears_in(name: str, source: str) -> bool:
    """Every word of a name is in the source (ignores case, accents and punctuation)."""
    words = re.findall(r"\w+", fold(name))
    source_words = set(re.findall(r"\w+", fold(source)))
    return bool(words) and all(w in source_words for w in words)
