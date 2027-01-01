"""The final document. A template, not a model: the client gets exactly the text the owners approved."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from data.pipelines.rfp_response.generators import FORMATS


def compose(metadata: dict[str, Any], currency: str | None, sections: list[dict[str, Any]], day: datetime) -> str:
    """Sections go in the BRIEFING's order of departments."""
    order = list(FORMATS)
    sections = sorted(sections, key=lambda s: order.index(s["department"]))
    client = metadata.get("client_name") or "the client"
    facts = [("Prepared for", client), ("Client reference", metadata.get("client_reference")),
             ("Prepared by", "Nexova"), ("Date", f"{day.day} {day:%B %Y}"), ("Currency", currency),
             ("Services", ", ".join(FORMATS[s["department"]].title for s in sections))]
    header = "\n".join(f"- **{label}:** {value}" for label, value in facts if value)
    return "\n\n".join([f"# Pricing proposal for {client}", header, *(s["content"].strip() for s in sections)]) + "\n"
