"""PDF -> Markdown with MarkItDown. No agent ever sees the PDF itself."""
from __future__ import annotations

import re
from pathlib import Path

# A page of scanned images converts to (almost) nothing. That isn't "not an RFP": nobody read it.
MIN_TEXT_CHARS = 80

# Bullets whose glyph pdfminer can't name come out as "(cid:127)".
_CID_BULLET = re.compile(r"^\(cid:\d+\)\s*", re.M)
_CID = re.compile(r"\(cid:\d+\)")


class UnreadableDocument(Exception):
    """The PDF has no usable text. Running it again won't help."""


def clean_markdown(text: str) -> str:
    text = _CID.sub("", _CID_BULLET.sub("- ", text.replace("\x00", "").replace("\f", "\n\n")))
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def pdf_to_markdown(pdf_path: Path) -> str:
    from markitdown import MarkItDown

    if not pdf_path.is_file():
        raise UnreadableDocument("The uploaded PDF is missing from storage. Upload it again.")
    try:
        text = MarkItDown(enable_plugins=False).convert_local(str(pdf_path)).text_content or ""
    except Exception as exc:
        raise UnreadableDocument("The PDF could not be opened. It may be damaged or password-protected.") from exc
    markdown = clean_markdown(text)
    if len(markdown) < MIN_TEXT_CHARS:
        raise UnreadableDocument("The PDF has no readable text. It may be a scan: upload a text-based PDF.")
    return markdown


def split_blocks(markdown: str) -> dict[str, str]:
    """Number the paragraphs (B1, B2...). The orchestrator picks blocks by id and code copies their
    text, so a department extract can only contain words that are in the document."""
    parts = [p.strip() for p in re.split(r"\n\s*\n", markdown) if p.strip()]
    return {f"B{i}": part for i, part in enumerate(parts, start=1)}
